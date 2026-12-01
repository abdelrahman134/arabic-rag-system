#!/usr/bin/env python3
"""`make benchmark-one`: measure the LLM currently configured in .env (GPU_REMEASURE #19).

For the model in .env (LLM_MODEL / LLM_DIR, VLLM_* limits) it:
  1. starts the stack in a separate Docker Compose project, "rag-bench", with its own
     database, index and storage. The synthetic evaluation corpus is ingested there once,
     so production data is never touched;
  2. runs the full answer evaluation (119 questions, same rule-based grader as development);
  3. runs the 50-user load test (Locust, 10 minutes);
  4. samples GPU memory with nvidia-smi and reads the KV-cache size from the vLLM log;
and appends ONE row to eval/reports/server_models.md, with the #19 verdicts R1/R2/R3.
Switch the model in .env and run it again for the next candidate (docs/SERVER_DAY.md).

    make benchmark-one                 # about 1 hour
    make benchmark-one ARGS=--clean    # also remove the rag-bench volumes afterwards

Stop the production stack first: both use the GPU. Standard library only.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_models as bm

TABLE = bm.REPORTS / "server_models.md"
HEADER = (
    "# Models measured on the server (`make benchmark-one`)\n\n"
    "Pass rules: GPU_REMEASURE.md #19. R1 quality (accuracy ≥ 93.6 %, language ≥ 98 %, "
    "correct not found ≥ 93 %, citation ≥ 95 %, 0 leaks), R2 latency (p95 < 30 s at "
    "50 users, errors ≤ 1 %), R3 fit (no out-of-memory, KV cache ≥ 48,000 tokens).\n\n"
    "| Date | Model | GPU | Accuracy | Lang. | Not found | Cit. | Leaks | p50 / p95 (s) "
    "| Errors | VRAM peak | KV tokens | R1 | R2 | R3 |\n"
    "|---|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|:-:|:-:|:-:|\n"
)


def read_env(path: Path) -> dict[str, str]:
    """KEY=value lines of .env (comments and quotes removed)."""
    out: dict[str, str] = {}
    for line in path.read_text("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.split(" #")[0].strip().strip("'\"")
    return out


def current_candidate(env: dict[str, str]) -> dict[str, Any]:
    """The model .env configures, in the shape benchmark_models expects."""
    model, folder = env.get("LLM_MODEL", ""), env.get("LLM_DIR", "")
    if model in ("", "UNSET") or folder in ("", "UNSET"):
        sys.exit("set LLM_MODEL and LLM_DIR in .env first (docs/SERVER_DAY.md step 5)")
    return {
        "name": model,
        "runtime": "vllm",
        "repo": f"local/{folder}",
        "licence": env.get("LLM_LICENCE", "see GPU_REMEASURE.md #19"),
        "env": {},
    }


def fmt_row(res: dict[str, Any], gates: dict[str, Any], gpu: str) -> str:
    g = bm.gates_for(res, gates)
    ev, ld = res.get("eval", {}), res.get("load", {})
    pct = lambda v: "—" if v is None else f"{v:.1%}"  # noqa: E731
    mark = lambda b: "—" if b is None else ("✓" if b else "✗")  # noqa: E731
    vram = f"{res['vram_peak_mib'] / 1024:.1f} GB" if res.get("vram_peak_mib") else "—"
    lat = f"{ld['p50_s']:.1f} / {ld['p95_s']:.1f}" if "p95_s" in ld else "—"
    cells = [
        datetime.now(UTC).strftime("%Y-%m-%d"),
        f"{res['name']} ({res['model'].split('/')[-1]})",
        gpu,
        pct(ev.get("accuracy")),
        pct(ev.get("language_match")),
        pct(ev.get("not_found_correct")),
        pct(ev.get("citation_file")),
        str(ev.get("permission_leaks", "—")),
        lat,
        pct(ld.get("error_rate")),
        vram,
        str(res.get("kv", {}).get("kv_tokens", "—")),
        mark(g["R1"]),
        mark(g["R2"]),
        mark(g["R3"]),
    ]
    row = "| " + " | ".join(cells) + " |"
    if g["why"]:
        row += "\n" + f"<!-- {res['name']}: {'; '.join(g['why'])} -->"
    return row


def append_row(row: str, table: Path = TABLE) -> None:
    table.parent.mkdir(parents=True, exist_ok=True)
    if not table.exists():
        table.write_text(HEADER, "utf-8")
    with table.open("a", encoding="utf-8") as fh:
        fh.write(row + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--clean", action="store_true", help="remove the rag-bench volumes at the end")
    ap.add_argument("--quick", action="store_true", help="rehearsal: 1 question/category, 3 users")
    ap.add_argument("--start-timeout", type=int, default=1800)
    ap.add_argument("--eval-timeout", type=int, default=6 * 3600)
    args = ap.parse_args()
    ns = argparse.Namespace(
        config=str(bm.ROOT / "configs" / "benchmark_models.json"),
        quick=args.quick,
        no_gpu=False,
        skip_model_check=False,
        extra_compose=None,
        start_timeout=args.start_timeout,
        eval_timeout=args.eval_timeout,
        candidates=None,
        force=True,
        clean=args.clean,
    )
    env_file = bm.ROOT / ".env"
    if not env_file.exists():
        sys.exit("no .env: run scripts/setup_server.sh first")
    running = (
        bm.run(
            [
                "docker",
                "compose",
                "-f",
                "docker-compose.prod.yml",
                "ps",
                "--services",
                "--status",
                "running",
            ],
            capture=True,
            check=False,
        ).stdout
        or ""
    )
    if {"api", "vllm"} & set(running.split()):
        sys.exit(
            "the production stack is running and uses the GPU: stop it first with\n"
            "  docker compose -f docker-compose.prod.yml stop"
        )
    cand = current_candidate(read_env(env_file))
    b = bm.Bench(ns)
    if not b.model_present(cand):
        sys.exit(f"no model files in models/llm/{cand['repo'].split('/')[-1]}")
    b.preflight()
    b.gpu_total_mib()
    b.base_up()
    b.ingest()
    bm.log(f"=== {cand['name']} ===")
    res = b.candidate(cand)
    b.state.setdefault("one", []).append(res)
    b.save()
    gpu = b.state.get("gpu", {})
    gpu_s = f"{gpu.get('name', '?')} {gpu.get('total_mib', 0) / 1024:.0f} GB" if gpu else "?"
    append_row(fmt_row(res, b.settings["gates"], gpu_s))
    b.compose(["stop"], env=b.interp_env(None), check=False)
    if args.clean:
        b.compose(["down", "-v"], env=b.interp_env(None), check=False)
    g = bm.gates_for(res, b.settings["gates"])
    print()
    print(f"{cand['name']}: R1 {g['R1']}, R2 {g['R2']}, R3 {g['R3']}")
    for why in g["why"]:
        print(f"  {why}")
    print(f"row appended to {TABLE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
