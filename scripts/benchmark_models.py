#!/usr/bin/env python3
"""Choose the generation LLM on the server: `make benchmark-models` (GPU_REMEASURE.md #19).

For every candidate in configs/benchmark_models.json this script, by itself:
  1. switches the LLM server and settings (vLLM or llama.cpp, model, limits);
  2. answers the full evaluation set (119 questions, eval/answer_eval.py, same grader as
     the development measurements);
  3. runs the load test (50 users, Locust) and records p50/p95 and errors;
  4. samples GPU memory (nvidia-smi) and the KV-cache capacity from the server's log;
and finally applies the #19 pass rules (R1 quality, R2 latency, R3 fit) and writes ONE
report with the recommendation: which model, and whether 12 GB is enough or a 24 GB GPU
is needed: eval/reports/benchmark_models_<date>.md (+ .json).

Isolation: everything runs in a separate Docker Compose project ("rag-bench") with its own
database, index and storage, built from the synthetic evaluation corpus (eval/corpus).
Production data is never touched; run it before go-live or in a quiet window (it uses
the GPU). Results are saved after each candidate, so a stopped run resumes.

    make benchmark-models                      # everything (hours: ~1 h per candidate)
    python3 scripts/benchmark_models.py --candidates qwen3-8b-awq,gemma-4-26b-a4b-offload
    python3 scripts/benchmark_models.py --report-only      # rebuild the report from saved results
    python3 scripts/benchmark_models.py --clean            # remove the rag-bench volumes afterwards

Only the Python standard library is used (the air-gapped server has no project venv).
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "rag-bench"
WORK = ROOT / "data" / "benchmark"
STATE = WORK / "state.json"
REPORTS = ROOT / "eval" / "reports"
API_PORT = 18000
BENCH_USER = "bench_load"
LLM_SERVICES = ("vllm", "llamacpp")


# --------------------------------------------------------------------------- helpers
def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def run(
    cmd: list[str],
    env: dict[str, str] | None = None,
    check: bool = True,
    timeout: float | None = None,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=ROOT,
        env={**os.environ, **(env or {})},
        check=check,
        timeout=timeout,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )


class Bench:
    """One benchmark session (state on disk, resumable)."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.cfg = json.loads(Path(args.config).read_text("utf-8"))
        self.settings = self.cfg["settings"]
        if args.quick:
            self.settings = {
                **self.settings,
                "users": 3,
                "spawn_rate": 3,
                "duration": "1m",
                "think_s": "2-5",
            }
        self.state: dict[str, Any] = (
            json.loads(STATE.read_text("utf-8")) if STATE.exists() else {"results": {}}
        )
        self.override = WORK / "bench.override.yml"
        self.password = self.state.setdefault("password", "Bench-" + secrets.token_hex(12))

    # ------------------------------------------------------------------ compose
    def compose(self, args: list[str], env: dict[str, str] | None = None, **kw: Any) -> Any:
        files = ["-f", "docker-compose.prod.yml", "-f", str(self.override)]
        for extra in self.args.extra_compose or []:
            files += ["-f", extra]
        return run(["docker", "compose", "-p", PROJECT, *files, *args], env=env, **kw)

    def save(self) -> None:
        WORK.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(self.state, indent=1), "utf-8")

    def _own(self, path: Path) -> None:
        """The backend runs as uid 10001 inside its container."""
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chown(path, 10001, 10001)
        except PermissionError:
            run(["sudo", "chown", "10001:10001", str(path)], check=False)

    def write_override(self, cand: dict[str, Any] | None) -> None:
        """Isolation + candidate settings for api/worker (rewritten per candidate)."""
        env = {"ENRICH_ENABLED": "false", "LLM_RUNTIME": "vllm"}  # descriptions off: same
        if cand:  # retrieval for every candidate; only generation differs
            env.update(
                LLM_RUNTIME=cand["runtime"],
                LLM_MODEL=cand["name"],
                ENRICH_MODEL=cand["name"],
                LLM_SERVING_PROVIDER_LABEL=f"{cand['runtime']}-local",
            )
            env.update(
                {k: v for k, v in cand.get("env", {}).items() if k.startswith(("LLM_", "ENRICH_"))}
            )
        env_yaml = "\n".join(f'      {k}: "{v}"' for k, v in sorted(env.items()))
        vols = (
            "      - ./data/benchmark/storage:/data/storage\n"
            "      - ./data/benchmark/eval-reports:/app/eval/reports\n"
            "      - ./eval:/app/eval-src:ro\n"
        )
        self.override.write_text(
            "# generated by scripts/benchmark_models.py (rag-bench project only)\n"
            "services:\n"
            "  frontend:\n    profiles: [disabled]\n"
            "  api:\n"
            f'    ports: ["127.0.0.1:{API_PORT}:8000"]\n'
            "    networks: [internal, edge]\n"
            f"    environment:\n{env_yaml}\n"
            f"    volumes:\n{vols}"
            "  worker:\n"
            f"    environment:\n{env_yaml}\n"
            f"    volumes:\n{vols}",
            "utf-8",
        )

    def interp_env(self, cand: dict[str, Any] | None) -> dict[str, str]:
        """Variables docker compose interpolates (which LLM container, model path, limits)."""
        if cand is None:
            return {"COMPOSE_PROFILES": ""}
        env = {"COMPOSE_PROFILES": cand["runtime"], "LLM_MODEL": cand["name"]}
        if cand["runtime"] == "vllm":
            env["LLM_DIR"] = cand["repo"].split("/")[-1]
        else:
            env["LLM_GGUF"] = cand["gguf"].split(":", 1)[1]
        env.update(
            {k: v for k, v in cand.get("env", {}).items() if k.startswith(("VLLM_", "LLAMACPP_"))}
        )
        return env

    # ------------------------------------------------------------------ steps
    def preflight(self) -> None:
        if not (ROOT / ".env").exists():
            sys.exit("no .env: run scripts/setup_server.sh (or install_offline.sh) first")
        if not (ROOT / "eval" / "corpus" / "ingest.json").exists():
            if not (ROOT / "backend" / ".venv" / "bin" / "python").exists():
                sys.exit(
                    "eval/corpus is missing: it ships in the offline bundle; in a git checkout "
                    "run `make install && make corpus` first"
                )
            log("generating the synthetic evaluation corpus (make corpus, deterministic)")
            run(["make", "corpus"])
        if shutil.which("docker") is None:
            sys.exit("docker not found")
        if not self.args.no_gpu and shutil.which("nvidia-smi") is None:
            sys.exit("nvidia-smi not found (use --no-gpu only for a CPU rehearsal)")
        for d in ("storage", "eval-reports"):
            self._own(WORK / d)
        # eval code is mounted read-only; the reports folder over it must be writable
        self.write_override(None)

    def model_present(self, cand: dict[str, Any]) -> bool:
        if self.args.skip_model_check:
            return True
        if cand["runtime"] == "vllm":
            p = ROOT / "models" / "llm" / cand["repo"].split("/")[-1]
            return p.is_dir() and any(p.glob("*.safetensors"))
        return (ROOT / "models" / "gguf" / cand["gguf"].split(":", 1)[1]).is_file()

    def base_up(self) -> None:
        log("starting databases (project rag-bench)")
        self.compose(
            ["up", "-d", "--wait", "postgres", "redis", "qdrant"], env=self.interp_env(None)
        )
        self.compose(["run", "--rm", "migrate"], env=self.interp_env(None))

    def ingest(self) -> None:
        if self.state.get("ingested") == ("quick" if self.args.quick else "full"):
            log("corpus already ingested")
            return
        log("ingesting the synthetic evaluation corpus (once; LLM descriptions off)")
        cmd = [
            "run",
            "--rm",
            "--no-deps",
            "worker",
            "sh",
            "-c",
            "rm -rf /tmp/eval && cp -r /app/eval-src /tmp/eval && "
            "python -m app.cli ingest /tmp/eval/corpus --metadata /tmp/eval/corpus/ingest.json"
            " --sync --create-roles" + self._subset_only(),
        ]
        self.compose(cmd, env=self.interp_env(None))
        self.compose(
            [
                "run",
                "--rm",
                "--no-deps",
                "-e",
                f"RAG_NEW_USER_PASSWORD={self.password}",
                "api",
                "python",
                "-m",
                "app.cli",
                "create-user",
                BENCH_USER,
                "--roles",
                "chat_user",
            ],
            env=self.interp_env(None),
            check=False,
        )
        self.state["ingested"] = "quick" if self.args.quick else "full"
        self.save()

    def _subset_only(self) -> str:
        if not self.args.quick:
            return ""
        files = []
        for line in (ROOT / "eval" / "subset.yaml").read_text("utf-8").splitlines():
            m = re.match(r"\s+-\s+(\S+)", line)
            if m and "/" in m.group(1):
                files.append(m.group(1))
        return " --only " + " ".join(files)

    def start_llm(self, cand: dict[str, Any]) -> str | None:
        """Serve the candidate; None when healthy, else the failure reason."""
        env = self.interp_env(cand)
        self.write_override(cand)
        self.compose(["rm", "-sf", *LLM_SERVICES], env=env, check=False, capture=True)
        log(f"starting {cand['runtime']} with {cand['name']}")
        self.compose(
            ["up", "-d", "--force-recreate", cand["runtime"], "api", "worker"], env=env, check=False
        )
        deadline = time.time() + self.args.start_timeout
        while time.time() < deadline:
            states = self._health()
            llm, api = states.get(cand["runtime"], ""), states.get("api", "")
            if "exited" in llm or "dead" in llm or "restarting" in llm:
                return self._llm_failure(cand, env)
            if (
                "healthy" in llm
                and "unhealthy" not in llm
                and "healthy" in api
                and "unhealthy" not in api
            ):
                return None
            time.sleep(10)
        return self._llm_failure(cand, env, timeout=True)

    def _health(self) -> dict[str, str]:
        out = (
            self.compose(
                ["ps", "-a", "--format", "{{.Service}}\t{{.State}} {{.Status}}"],
                env={},
                check=False,
                capture=True,
            ).stdout
            or ""
        )
        return {
            ln.split("\t")[0]: ln.split("\t", 1)[1].lower() for ln in out.splitlines() if "\t" in ln
        }

    def _llm_failure(self, cand: dict[str, Any], env: dict[str, str], timeout: bool = False) -> str:
        logs = (
            self.compose(
                ["logs", "--tail", "200", cand["runtime"]], env=env, check=False, capture=True
            ).stdout
            or ""
        )
        oom = re.search(
            r"out of memory|OutOfMemory|cudaMalloc failed|failed to allocate|"
            r"No available memory for the cache blocks",
            logs,
            re.I,
        )
        if oom:
            return f"out of GPU memory ({oom.group(0)})"
        tail = " | ".join(ln.strip() for ln in logs.splitlines()[-3:])[:300]
        return ("did not become healthy in time: " if timeout else "LLM server stopped: ") + tail

    def kv_info(self, cand: dict[str, Any]) -> dict[str, Any]:
        logs = (
            self.compose(
                ["logs", cand["runtime"]], env=self.interp_env(cand), check=False, capture=True
            ).stdout
            or ""
        )
        info: dict[str, Any] = {}
        m = re.search(r"GPU KV cache size:\s*([\d,]+)\s*tokens", logs)
        if m:
            info["kv_tokens"] = int(m.group(1).replace(",", ""))
        m = re.search(r"Maximum concurrency for ([\d,]+) tokens per request:\s*([\d.]+)x", logs)
        if m:
            info["max_concurrency"] = float(m.group(2))
            info["max_concurrency_at"] = int(m.group(1).replace(",", ""))
        if cand["runtime"] == "llamacpp":
            ctx = int(cand.get("env", {}).get("LLAMACPP_CTX_TOTAL", "65536"))
            info.setdefault("kv_tokens", ctx)  # llama.cpp allocates the whole context up front
            m = re.search(r"KV (?:self |buffer )?size\s*=\s*([\d.]+)\s*MiB", logs)
            if m:
                info["kv_mib"] = float(m.group(1))
        return info

    def evaluate(self, cand: dict[str, Any]) -> dict[str, Any]:
        log(f"evaluation set ({cand['name']})")
        per = " --per-category 1" if self.args.quick else ""
        label = f"bench_{cand['name']}"
        cmd = (
            "rm -rf /tmp/eval && cp -r /app/eval-src /tmp/eval && rm -rf /tmp/eval/reports && "
            "ln -s /app/eval/reports /tmp/eval/reports && cd /tmp && "
            f"python -m eval.answer_eval --label {label} --collection chunks --no-judge{per}"
        )
        r = self.compose(
            ["exec", "-T", "-w", "/tmp", "api", "sh", "-c", cmd],
            env=self.interp_env(cand),
            check=False,
            timeout=self.args.eval_timeout,
        )
        reports = sorted((WORK / "eval-reports").glob(f"answers_{label}_*.json"))
        if r.returncode not in (0, 1) or not reports:  # 1 = leaks found (still a report)
            return {"error": f"evaluation failed (exit {r.returncode})"}
        rep = json.loads(reports[-1].read_text("utf-8"))
        s = rep["summary"]
        return {
            k: s.get(k)
            for k in (
                "questions",
                "accuracy",
                "accuracy_answerable",
                "not_found_correct",
                "false_refusals",
                "language_match",
                "citation_file",
                "citation_location",
                "permission_leaks",
                "numbers_supported",
                "latency_p50_s",
            )
        } | {"report": reports[-1].name, "model_label": rep.get("model")}

    def load_test(self, cand: dict[str, Any]) -> dict[str, Any]:
        st = self.settings
        log(f"load test: {st['users']} users for {st['duration']} ({cand['name']})")
        venv = ROOT / "loadtest" / ".venv"
        if not (venv / "bin" / "locust").exists():
            run([sys.executable, "-m", "venv", str(venv)])
            wheels = os.environ.get("WHEELS") or (
                str(ROOT / "wheels") if (ROOT / "wheels").is_dir() else ""
            )
            pip = [str(venv / "bin" / "pip"), "install", "-q", "-r", "loadtest/requirements.txt"]
            run(pip + (["--no-index", "--find-links", wheels] if wheels else []))
        prefix = WORK / f"load_{cand['name']}"
        env = {
            "LOADTEST_USERNAME": BENCH_USER,
            "LOADTEST_PASSWORD": self.password,
            "LOADTEST_THINK_S": st["think_s"],
        }
        run(
            [
                str(venv / "bin" / "locust"),
                "-f",
                "loadtest/locustfile.py",
                "--headless",
                "-H",
                f"http://127.0.0.1:{API_PORT}",
                "-u",
                str(st["users"]),
                "-r",
                str(st["spawn_rate"]),
                "-t",
                st["duration"],
                "--csv",
                str(prefix),
                "--only-summary",
            ],
            env=env,
            check=False,
            capture=True,
        )
        stats = prefix.with_name(prefix.name + "_stats.csv")
        if not stats.exists():
            return {"error": "load test produced no results"}
        with stats.open(encoding="utf-8") as fh:
            by = {r["Name"]: r for r in csv.DictReader(fh)}
        a = by.get("chat: answer")
        if not a or not int(a["Request Count"]):
            return {"error": "no answers during the load test"}
        n, f = int(a["Request Count"]), int(a["Failure Count"])
        return {
            "questions": n,
            "failures": f,
            "error_rate": f / n,
            "p50_s": float(a["50%"]) / 1000,
            "p95_s": float(a["95%"]) / 1000,
        }

    # ------------------------------------------------------------------ GPU memory
    def gpu_total_mib(self) -> int | None:
        if self.args.no_gpu:
            return None
        out = (
            run(
                ["nvidia-smi", "--query-gpu=memory.total,name", "--format=csv,noheader,nounits"],
                capture=True,
                check=False,
            ).stdout
            or ""
        )
        try:
            total, name = out.splitlines()[0].split(",", 1)
            self.state["gpu"] = {"name": name.strip(), "total_mib": int(total)}
            return int(total)
        except (IndexError, ValueError):
            return None

    def sample_vram(self, stop: threading.Event, peak: dict[str, int]) -> None:
        while not stop.is_set():
            if not self.args.no_gpu:
                out = (
                    run(
                        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                        capture=True,
                        check=False,
                    ).stdout
                    or "0"
                )
                with contextlib.suppress(IndexError, ValueError):
                    peak["mib"] = max(peak.get("mib", 0), int(out.split()[0]))
            stop.wait(2)

    # ------------------------------------------------------------------ main loop
    def candidate(self, cand: dict[str, Any]) -> dict[str, Any]:
        res: dict[str, Any] = {
            "name": cand["name"],
            "runtime": cand["runtime"],
            "licence": cand.get("licence"),
            "model": cand.get("repo") or cand.get("gguf"),
            "env": cand.get("env", {}),
            "started": datetime.now(UTC).isoformat(),
        }
        if not self.model_present(cand):
            res["skipped"] = "model files not found under models/ (download them first)"
            return res
        failure = self.start_llm(cand)
        if failure:
            res["fit_error"] = failure
            return res
        res["kv"] = self.kv_info(cand)
        stop, peak = threading.Event(), {}
        sampler = threading.Thread(target=self.sample_vram, args=(stop, peak), daemon=True)
        sampler.start()
        try:
            res["eval"] = self.evaluate(cand)
            res["load"] = self.load_test(cand)
        finally:
            stop.set()
            sampler.join(timeout=5)
        res["vram_peak_mib"] = peak.get("mib")
        states = self._health()
        if any(x in states.get(cand["runtime"], "") for x in ("exited", "restarting")):
            res["fit_error"] = self._llm_failure(cand, self.interp_env(cand))
        res["finished"] = datetime.now(UTC).isoformat()
        return res

    def run_all(self) -> None:
        self.preflight()
        self.gpu_total_mib()
        self.base_up()
        self.ingest()
        wanted = set(self.args.candidates.split(",")) if self.args.candidates else None
        for cand in self.cfg["candidates"]:
            if wanted and cand["name"] not in wanted:
                continue
            prev = self.state["results"].get(cand["name"])
            if prev and not prev.get("skipped") and not self.args.force:
                log(f"{cand['name']}: done earlier (use --force to repeat)")
                continue
            log(f"=== candidate {cand['name']} ===")
            self.state["results"][cand["name"]] = self.candidate(cand)
            self.save()
            write_report(self.state, self.settings, self.args.quick)
        self.compose(["stop"], env=self.interp_env(None), check=False)
        if self.args.clean:
            self.compose(["down", "-v"], env=self.interp_env(None), check=False)


# --------------------------------------------------------------------------- report
def gates_for(res: dict[str, Any], gates: dict[str, Any]) -> dict[str, Any]:
    """R1 / R2 / R3 with the reasons a gate failed."""
    out: dict[str, Any] = {"R1": None, "R2": None, "R3": None, "why": []}
    if res.get("skipped"):
        return out
    if res.get("fit_error"):
        out["R3"] = False
        out["why"].append(f"R3: {res['fit_error']}")
        return out
    ev, ld = res.get("eval", {}), res.get("load", {})
    if "error" in ev:
        out["why"].append(f"R1: {ev['error']}")
        out["R1"] = False
    else:
        checks = [
            ("accuracy", ev.get("accuracy"), gates["accuracy"]),
            ("language match", ev.get("language_match"), gates["language_match"]),
            ("correct not found", ev.get("not_found_correct"), gates["not_found_correct"]),
            ("citation (file)", ev.get("citation_file"), gates["citation_file"]),
        ]
        r1 = True
        for label, v, need in checks:
            if v is None or v < need:
                r1 = False
                out["why"].append(f"R1: {label} {v if v is None else f'{v:.1%}'} < {need:.1%}")
        if (ev.get("permission_leaks") or 0) > gates["permission_leaks"]:
            r1 = False
            out["why"].append(f"R1: {ev['permission_leaks']} permission leak(s)")
        out["R1"] = r1
    if "error" in ld:
        out["R2"] = False
        out["why"].append(f"R2: {ld['error']}")
    else:
        r2 = ld["p95_s"] < gates["p95_s"] and ld["error_rate"] <= gates["max_error_rate"]
        if not r2:
            out["why"].append(f"R2: p95 {ld['p95_s']:.1f} s, errors {ld['error_rate']:.1%}")
        out["R2"] = r2
    kv = res.get("kv", {}).get("kv_tokens")
    r3 = kv is None or kv >= gates["kv_tokens_min"]
    if not r3:
        out["why"].append(f"R3: KV cache {kv} tokens < {gates['kv_tokens_min']}")
    out["R3"] = r3
    return out


def recommend(state: dict[str, Any], gates: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    results = [r for r in state["results"].values() if not r.get("skipped")]
    g = {r["name"]: gates_for(r, gates) for r in results}
    gpu = state.get("gpu", {})
    gb = round(gpu.get("total_mib", 0) / 1024) if gpu else None
    card = f"this {gb} GB GPU ({gpu.get('name')})" if gb else "this machine"
    passing = [
        r for r in results if g[r["name"]]["R1"] and g[r["name"]]["R2"] and g[r["name"]]["R3"]
    ]
    if passing:
        best = max(passing, key=lambda r: (r["eval"]["accuracy"], -r["load"]["p95_s"]))
        size = (
            "**12 GB is enough**"
            if gb and gb <= 16
            else f"{card} is enough (12 GB was not measured on this machine)"
        )
        return (
            f"Use **{best['name']}** ({best['runtime']}). It passes R1, R2 and R3 on {card}: "
            f"accuracy {best['eval']['accuracy']:.1%}, p95 {best['load']['p95_s']:.1f} s at "
            f"{state.get('users', 50)} users. {size}."
        ), best
    quality = [r for r in results if g[r["name"]]["R1"]]
    if quality:
        best = max(quality, key=lambda r: r["eval"]["accuracy"])
        reasons = "; ".join(x for x in g[best["name"]]["why"] if not x.startswith("R1"))
        return (
            f"**A 24 GB GPU is needed.** {best['name']} meets the quality gate "
            f"(accuracy {best['eval']['accuracy']:.1%}) but not latency/fit on {card} "
            f"({reasons}). On a 24 GB GPU run `make benchmark-models` again with "
            "profile_24gb_plus to confirm."
        ), None
    if not results:
        return "No candidate was run (all skipped: download the models first).", None
    return (
        "**No candidate meets the quality gate (R1) on this GPU.** A larger model is "
        "needed, which means a 24 GB GPU: add bigger candidates to "
        "configs/benchmark_models.json and re-run on a 24 GB card. Do not go live with "
        "a model that fails R1."
    ), None


def write_report(state: dict[str, Any], settings: dict[str, Any], quick: bool) -> Path:
    gates = settings["gates"]
    state["users"] = settings["users"]
    verdict, best = recommend(state, gates)
    pct = lambda v: "—" if v is None else f"{v:.1%}"  # noqa: E731
    gpu = state.get("gpu", {})
    lines = [
        "# Model benchmark (GPU_REMEASURE.md #19)",
        "",
        f"Generated {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} by "
        "`make benchmark-models`. "
        f"GPU: {gpu.get('name', 'none (CPU rehearsal)')}"
        + (f", {gpu['total_mib'] / 1024:.0f} GB." if gpu else "."),
        f"Load test: {settings['users']} users, {settings['duration']}, "
        f"think {settings['think_s']} s. "
        "Evaluation: full synthetic set, same grader as development; LLM descriptions off "
        "(identical retrieval for every candidate).",
    ]
    if quick:
        lines += [
            "",
            "> **QUICK REHEARSAL**: 1 question per category, 3 users for 1 minute, "
            "subset corpus. Not a basis for any decision.",
        ]
    lines += ["", "## Recommendation", "", verdict, ""]
    if best:
        env = {
            "LLM_RUNTIME": best["runtime"],
            "COMPOSE_PROFILES": best["runtime"],
            "LLM_MODEL": best["name"],
            "ENRICH_MODEL": best["name"],
        }
        if best["runtime"] == "vllm":
            env["LLM_DIR"] = best["model"].split("/")[-1]
        else:
            env["LLM_GGUF"] = best["model"].split(":", 1)[1]
        env.update(best.get("env", {}))
        mc = best.get("kv", {}).get("max_concurrency")
        if mc:
            env["CONCURRENCY_CHAT_MAX_INFLIGHT"] = str(max(1, int(mc)))
        lines += [
            "Put these lines in `.env`, then `docker compose -f docker-compose.prod.yml up -d` "
            "and `make doctor`:",
            "",
            "```",
            *[f"{k}={v}" for k, v in env.items()],
            "```",
            "",
        ]
    lines += [
        "## Candidates",
        "",
        "| Candidate | Runtime | Accuracy | Lang. | Not found | Cit. | Leaks | p50 / p95 (s) "
        "| Errors | VRAM peak | KV tokens | R1 | R2 | R3 |",
        "|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|:-:|:-:|:-:|",
    ]
    mark = lambda b: "—" if b is None else ("✓" if b else "✗")  # noqa: E731
    for r in state["results"].values():
        g = gates_for(r, gates)
        ev, ld = r.get("eval", {}), r.get("load", {})
        vram = f"{r['vram_peak_mib'] / 1024:.1f} GB" if r.get("vram_peak_mib") else "—"
        lines.append(
            f"| {r['name']} | {r['runtime']} | {pct(ev.get('accuracy'))} | "
            f"{pct(ev.get('language_match'))} | "
            f"{pct(ev.get('not_found_correct'))} | {pct(ev.get('citation_file'))} | "
            f"{ev.get('permission_leaks', '—')} | "
            + (f"{ld['p50_s']:.1f} / {ld['p95_s']:.1f}" if "p95_s" in ld else "—")
            + f" | {pct(ld.get('error_rate'))} | {vram} | "
            f"{r.get('kv', {}).get('kv_tokens', '—')} | "
            f"{mark(g['R1'])} | {mark(g['R2'])} | {mark(g['R3'])} |"
        )
    lines += ["", "## Notes per candidate", ""]
    for r in state["results"].values():
        g = gates_for(r, gates)
        note = r.get("skipped") or "; ".join(g["why"]) or "passes every gate"
        lines.append(f"- **{r['name']}** ({r.get('licence')}): {note}")
    lines += [
        "",
        "## Pass rules",
        "",
        f"- R1 quality: accuracy ≥ {gates['accuracy']:.1%}, "
        f"language ≥ {gates['language_match']:.0%}, "
        f"correct not found ≥ {gates['not_found_correct']:.0%}, citation (file) ≥ "
        f"{gates['citation_file']:.0%}, 0 leaks.",
        f"- R2 latency: p95 < {gates['p95_s']:.0f} s at {settings['users']} users, errors ≤ "
        f"{gates['max_error_rate']:.0%}.",
        f"- R3 fit: no out-of-memory; KV cache ≥ {gates['kv_tokens_min']:,} tokens (vLLM).",
        "- 12 GB is enough if a candidate passes all three on the 12 GB card; otherwise a "
        "24 GB GPU is needed (or, if no candidate passes R1, a larger model on 24 GB).",
        "- Early warning (D-032): ALLaM 2 7B scored 60.7 % with a 4K context in development.",
    ]
    REPORTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    md = REPORTS / f"benchmark_models_{stamp}.md"
    md.write_text("\n".join(lines) + "\n", "utf-8")
    (REPORTS / f"benchmark_models_{stamp}.json").write_text(
        json.dumps(
            {"verdict": verdict, "settings": settings, **state}, indent=1, default=str
        ).replace(state.get("password", "\0"), "***"),
        "utf-8",
    )
    log(f"report: {md}")
    return md


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default=str(ROOT / "configs" / "benchmark_models.json"))
    ap.add_argument("--candidates", help="comma-separated names (default: all)")
    ap.add_argument("--force", action="store_true", help="repeat candidates already measured")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--clean", action="store_true", help="remove the rag-bench volumes at the end")
    ap.add_argument("--quick", action="store_true", help="rehearsal: tiny subset, 3 users, 1 min")
    ap.add_argument("--no-gpu", action="store_true", help="CPU rehearsal (no nvidia-smi)")
    ap.add_argument("--skip-model-check", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--extra-compose", action="append", help=argparse.SUPPRESS)
    ap.add_argument("--start-timeout", type=int, default=1800)
    ap.add_argument("--eval-timeout", type=int, default=6 * 3600)
    args = ap.parse_args()
    b = Bench(args)
    if args.report_only:
        write_report(b.state, b.settings, args.quick)
        if args.clean:
            b.compose(["down", "-v"], env=b.interp_env(None), check=False)
        return 0
    b.run_all()
    print()
    print(recommend(b.state, b.settings["gates"])[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
