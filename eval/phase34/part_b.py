"""Helpers of ``scripts/run_on_my_computer.sh`` (standard library only; runs on the host).

guard     stop when a remote model address is configured
sample    a fixed stratified sample of the question bank, the same for every version
compare   is the new version worse anywhere? (exit 1: yes)
gpu       record the GPU memory until the parent stops it
choose    the best measured GPU setting
report    one results file: numbers only, no question, answer, name or secret
"""

from __future__ import annotations

import json
import math
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
LOCAL = {
    "llm",
    "vllm",
    "llamacpp",
    "localhost",
    "127.0.0.1",
    "::1",
    "postgres",
    "redis",
    "qdrant",
}
VRAM_LIMIT_MB = 11.8 * 1024


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text("utf-8").splitlines():
        m = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line)
        if m:
            out[m[1]] = re.sub(r"\s+#.*$", "", m[2]).strip().strip("\"'")
    return out


def guard(env: dict[str, str]) -> list[str]:
    """Names of settings (never their values) that would send text to another machine."""
    bad = []
    if env.get("ALLOW_REMOTE_MODELS", "false").lower() != "false":
        bad.append("ALLOW_REMOTE_MODELS is not false")
    for k, v in env.items():
        if k.endswith("_PROVIDER") and v.lower() == "remote":
            bad.append(f"{k} is remote")
        if k.endswith("BASE_URL") and v and (urlsplit(v).hostname or "") not in LOCAL:
            bad.append(f"{k} is not a local address")
    return bad


def rows_of(path: Path) -> list[dict[str, Any]]:
    d = json.loads(path.read_text("utf-8"))
    return list(d.get("rows") or d.get("results") or [])


def lang(r: dict[str, Any]) -> str:
    x = r.get("lang") or r.get("language")
    if x in ("ar", "en"):
        return str(x)
    return "ar" if re.search(r"[\u0600-\u06ff]", str(r.get("question", ""))) else "en"


def wilson(k: int, n: int) -> tuple[float, float]:
    """95 % interval of a share."""
    if not n:
        return 0.0, 1.0
    z, p = 1.96, k / n
    mid, d = p + z * z / (2 * n), 1 + z * z / n
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return round((mid - half) / d, 3), round((mid + half) / d, 3)


def score(path: Path) -> dict[str, Any]:
    """Passed / asked per language."""
    out: dict[str, Any] = {}
    rows = rows_of(path)
    for name in ("ar", "en"):
        sel = [r for r in rows if lang(r) == name]
        if not sel:
            continue
        k = sum(bool(r.get("passed")) for r in sel)
        t = sorted(float(r.get("seconds") or 0) for r in sel)
        out[name] = {
            "n": len(sel), "passed": k, "share": round(k / len(sel), 3), "ci95": wilson(k, len(sel)),
            "p50_s": round(statistics.median(t), 1), "p95_s": round(t[int(0.95 * (len(t) - 1))], 1),
        }  # fmt: skip
        no = [r for r in sel if r.get("expect_not_found")]
        if no:
            out[name]["not_found_right"] = (
                f"{sum(bool(r.get('abstained')) for r in no)}/{len(no)}"
            )
        if any("permission_leak" in r for r in sel):
            out[name]["permission_leaks"] = sum(
                bool(r.get("permission_leak")) for r in sel
            )
    return out


def compare(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Where ``new`` passes fewer questions than ``old`` (same suite, same language)."""
    worse = []
    for suite, langs in old.items():
        for name, o in langs.items():
            n = new.get(suite, {}).get(name)
            if n is None or n["n"] != o["n"]:
                worse.append(f"{suite} {name}: not the same questions")
            elif n["passed"] < o["passed"]:
                worse.append(
                    f"{suite} {name}: {o['passed']}/{o['n']} -> {n['passed']}/{n['n']}"
                )
            elif n.get("permission_leaks"):
                worse.append(
                    f"{suite} {name}: {n['permission_leaks']} permission leak(s)"
                )
    return worse


def scores(folder: Path, label: str) -> dict[str, Any]:
    return {
        p.name.split("__")[0]: score(p) for p in sorted(folder.glob(f"*__{label}.json"))
    }


def choose(folder: Path) -> dict[str, Any] | None:
    """Within memory, without errors, quickest p95 at 10 users."""
    ok = []
    for p in sorted(folder.glob("tune_*.json")):
        d = json.loads(p.read_text("utf-8"))
        ten = next((x for x in d["levels"] if x["users"] == 10), None)
        if (
            ten
            and ten["p95_s"]
            and not ten["errors"]
            and 0 < d["peak_vram_mb"] < VRAM_LIMIT_MB
        ):
            ok.append((ten["p95_s"], d["name"], d))
    return min(ok, key=lambda x: x[:2])[2] if ok else None


def report(folder: Path) -> dict[str, Any]:
    """Everything measured, from the result files."""
    out: dict[str, Any] = {"date": time.strftime("%Y-%m-%d"), "steps": {}, "suites": {}}
    for p in sorted((folder / "done").glob("*")):
        out["steps"][p.name] = p.read_text("utf-8").strip() or "done"
    for label in ("old", "p33", "p35"):
        out["suites"][label] = scores(folder, label)
    out["p33_worse_than_old"] = compare(out["suites"]["old"], out["suites"]["p33"])
    out["p35_worse_than_p33"] = compare(out["suites"]["p33"], out["suites"]["p35"])
    for p in sorted(folder.glob("security__*.json")):
        d = json.loads(p.read_text("utf-8"))
        out.setdefault("security", {})[p.stem.split("__")[1]] = {
            "unauthorized": sum(
                int(v.get("unauthorized_count", 0)) for v in (d.get("authorization") or {}).values()
            ),
            "injection": {
                k: v for k, v in (d.get("prompt_injection_summary") or {}).items()
                if isinstance(v, int | float)
            },
        }  # fmt: skip
    keep = ("name", "settings", "levels", "llm", "peak_vram_mb", "inflight")
    out["tune"] = [
        {k: v for k, v in json.loads(p.read_text("utf-8")).items() if k in keep}
        for p in sorted([*folder.glob("tune_*.json"), *folder.glob("soak.json")])
    ]
    best = choose(folder)
    out["tune_best"] = best["name"] if best else None
    p = folder / "ocr.json"
    if p.exists():
        out["ocr"] = json.loads(p.read_text("utf-8"))
    return out


def markdown(r: dict[str, Any]) -> str:
    lines = [f"# Results from the real computer, {r['date']}", ""]
    lines += [
        "| Test | Language | Old | Phase 33 | Phase 35 |",
        "|---|---|---|---|---|",
    ]
    s = r["suites"]
    for suite in sorted({k for v in s.values() for k in v}):
        for name in ("ar", "en"):
            cells = []
            for label in ("old", "p33", "p35"):
                x = s[label].get(suite, {}).get(name)
                cells.append(
                    f"{x['passed']}/{x['n']} ({x['ci95'][0]:.0%}-{x['ci95'][1]:.0%})"
                    if x
                    else "-"
                )
            if any(c != "-" for c in cells):
                lines.append(f"| {suite} | {name} | " + " | ".join(cells) + " |")
    for k in ("p33_worse_than_old", "p35_worse_than_p33"):
        lines += ["", f"**{k.replace('_', ' ')}:** " + ("; ".join(r[k]) or "nowhere")]
    if r["tune"]:
        lines += [
            "",
            "| GPU setting | Users | p50 s | p95 s | Errors | Peak VRAM MB |",
            "|" + "---|" * 6,
        ]
        for t in r["tune"]:
            for x in t["levels"]:
                lines.append(
                    f"| {t['name']} | {x['users']} | {x['p50_s']} | {x['p95_s']} | {x['errors']} | "
                    f"{t['peak_vram_mb']} |"
                )
        lines += ["", f"Best setting: **{r['tune_best'] or 'none fits'}**"]
    for k in ("security", "ocr", "steps"):
        if r.get(k):
            lines += ["", f"## {k}", "```json", json.dumps(r[k], indent=1), "```"]
    return "\n".join(lines) + "\n"


def secrets_in(text: str, env: dict[str, str]) -> list[str]:
    """Names of settings whose secret value appears in ``text``."""
    return [
        k for k, v in env.items()
        if re.search(r"PASSWORD|SECRET|KEY|TOKEN", k) and len(v) >= 6 and v in text
    ]  # fmt: skip


def main(argv: list[str]) -> int:
    cmd, *rest = argv
    if cmd == "guard":
        bad = guard(read_env(Path(rest[0])))
        for b in bad:
            print(f"  {b}")
        return 1 if bad else 0
    if cmd == "sample":
        sys.path.insert(0, str(ROOT))
        from eval.sampling import stratified

        src, dst, n = Path(rest[0]), Path(rest[1]), int(rest[2])
        items = [
            json.loads(x) for x in src.read_text("utf-8").splitlines() if x.strip()
        ]
        got = stratified(
            items, n, language="lang" if "lang" in items[0] else "language"
        )
        if len(got) < n:
            print(f"only {len(got)} questions in {src}, {n} are needed")
            return 1
        dst.write_text(
            "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in got), "utf-8"
        )
        print(f"{len(got)} questions")
        return 0
    if cmd == "enough":  # were so many questions really scored?
        got_n = len(rows_of(Path(rest[0])))
        print(f"{got_n} questions scored")
        return 0 if got_n >= int(rest[1]) else 1
    if cmd == "compare":
        worse = compare(scores(Path(rest[0]), rest[1]), scores(Path(rest[0]), rest[2]))
        for w in worse:
            print(f"  WORSE {w}")
        return 1 if worse else 0
    if cmd == "gpu":
        out = Path(rest[0])
        peak = 0
        while True:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, check=False,
            )  # fmt: skip
            peak = max([peak, *(int(x) for x in r.stdout.split() if x.isdigit())])
            out.write_text(str(peak), "utf-8")
            time.sleep(1)
    if cmd == "add":  # name, settings and peak memory to a load result
        p = Path(rest[0])
        d = json.loads(p.read_text("utf-8"))
        d |= {
            "name": rest[1],
            "settings": rest[2],
            "peak_vram_mb": int(Path(rest[3]).read_text()),
        }
        p.write_text(json.dumps(d, indent=1), "utf-8")
        return 0
    if cmd == "choose":
        best = choose(Path(rest[0]))
        print(best["settings"] if best else "")
        return 0 if best else 1
    if cmd == "report":
        folder, env = Path(rest[0]), read_env(Path(rest[1]))
        r = report(folder)
        text = markdown(r) + "\n```json\n" + json.dumps(r, indent=1) + "\n```\n"
        if found := secrets_in(text, env):
            print(f"not written: it would contain the value of {', '.join(found)}")
            return 1
        sys.path.insert(0, str(ROOT / "scripts"))
        import secret_scan

        lines = (("results", n, x) for n, x in enumerate(text.splitlines(), 1))
        if hits := secret_scan.scan(lines, []):
            print("not written: " + "; ".join(hits))
            return 1
        (folder / "RESULTS_TO_SEND.md").write_text(text, "utf-8")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
