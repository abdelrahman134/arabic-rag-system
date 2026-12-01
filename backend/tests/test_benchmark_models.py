"""make benchmark-models: #19 pass rules, recommendation and report (no Docker needed)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "benchmark_models", ROOT / "scripts" / "benchmark_models.py"
)
assert spec and spec.loader
bm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bm)
CFG = json.loads((ROOT / "configs" / "benchmark_models.json").read_text("utf-8"))
GATES = CFG["settings"]["gates"]


def _res(name: str, acc: float, p95: float, kv: int = 60000, **kw: Any) -> dict[str, Any]:
    ev = {
        "accuracy": acc,
        "language_match": 0.99,
        "not_found_correct": 0.95,
        "citation_file": 0.97,
        "permission_leaks": 0,
    }
    ev.update(kw.pop("ev", {}))
    return {
        "name": name,
        "runtime": "vllm",
        "model": f"Org/{name}",
        "env": {},
        "licence": "Apache-2.0",
        "eval": ev,
        "load": {
            "p50_s": p95 / 2,
            "p95_s": p95,
            "error_rate": 0.0,
            "questions": 100,
            "failures": 0,
        },
        "kv": {"kv_tokens": kv, "max_concurrency": 18.4},
        **kw,
    }


def test_config_candidates_are_complete() -> None:
    names = [c["name"] for c in CFG["candidates"]]
    assert len(names) == len(set(names))
    for c in CFG["candidates"]:
        assert c["runtime"] in ("vllm", "llamacpp")
        assert ("repo" in c) if c["runtime"] == "vllm" else (":" in c["gguf"])
        assert c.get("licence")
    assert any(
        c["name"].startswith("gemma-4-26b-a4b")
        and c.get("env", {}).get("LLAMACPP_N_CPU_MOE") not in (None, "0")
        for c in CFG["candidates"]
    ), "26B-A4B with CPU offload must be benchmarked"


def test_gates() -> None:
    assert bm.gates_for(_res("a", 0.95, 20), GATES) | {"why": []} == {
        "R1": True,
        "R2": True,
        "R3": True,
        "why": [],
    }
    g = bm.gates_for(_res("b", 0.90, 40, kv=20000, ev={"permission_leaks": 1}), GATES)
    assert (g["R1"], g["R2"], g["R3"]) == (False, False, False)
    assert any("leak" in w for w in g["why"]) and any("accuracy" in w for w in g["why"])
    oom = bm.gates_for({"name": "c", "runtime": "vllm", "fit_error": "out of GPU memory"}, GATES)
    assert oom["R3"] is False and oom["R1"] is None


@pytest.mark.parametrize(
    ("gb", "results", "expect"),
    [
        (12, [_res("small", 0.94, 12), _res("big", 0.96, 25)], "Use **big**"),
        (12, [_res("small", 0.94, 12)], "**12 GB is enough**"),
        (12, [_res("q", 0.97, 45), _res("weak", 0.80, 10)], "24 GB GPU is needed"),
        (12, [_res("weak", 0.80, 10)], "No candidate meets the quality gate"),
        (24, [_res("big", 0.96, 25)], "12 GB was not measured"),
    ],
)
def test_recommendation(gb: int, results: list[dict[str, Any]], expect: str) -> None:
    state = {
        "gpu": {"name": "GPU", "total_mib": gb * 1024},
        "results": {r["name"]: r for r in results},
    }
    verdict, _ = bm.recommend(state, GATES)
    assert expect in verdict


def test_report_written_without_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bm, "REPORTS", tmp_path)
    state = {
        "password": "Bench-secretvalue123",
        "gpu": {"name": "RTX", "total_mib": 12288},
        "results": {
            "small": _res("small", 0.94, 12),
            "gone": {"name": "gone", "runtime": "llamacpp", "skipped": "missing"},
        },
    }
    md = bm.write_report(state, CFG["settings"], quick=False)
    text = md.read_text("utf-8")
    assert "## Recommendation" in text and "LLM_MODEL=small" in text
    assert "CONCURRENCY_CHAT_MAX_INFLIGHT=18" in text and "gone" in text
    assert "secretvalue" not in md.with_suffix(".json").read_text("utf-8")


def _one() -> Any:
    spec1 = importlib.util.spec_from_file_location(
        "benchmark_one", ROOT / "scripts" / "benchmark_one.py"
    )
    assert spec1 and spec1.loader
    mod = importlib.util.module_from_spec(spec1)
    spec1.loader.exec_module(mod)
    return mod


def test_benchmark_one_row(tmp_path: Path) -> None:
    one = _one()
    env_file = tmp_path / ".env"
    env_file.write_text("# x\nLLM_MODEL=qwen3-8b-awq  # chosen\nLLM_DIR='Qwen3-8B-AWQ'\n", "utf-8")
    cand = one.current_candidate(one.read_env(env_file))
    assert cand["name"] == "qwen3-8b-awq" and cand["repo"].endswith("/Qwen3-8B-AWQ")
    res = _res("qwen3-8b-awq", 0.95, 22.0) | {"vram_peak_mib": 11264, "model": "local/Qwen3-8B-AWQ"}
    table = tmp_path / "server_models.md"
    one.append_row(one.fmt_row(res, GATES, "RTX 12 GB"), table)
    one.append_row(
        one.fmt_row(_res("weak", 0.80, 40.0) | {"model": "local/W"}, GATES, "RTX"), table
    )
    text = table.read_text("utf-8")
    assert text.startswith("# Models measured on the server")
    row = next(ln for ln in text.splitlines() if ln.startswith("| 20") and "qwen3" in ln)
    assert "95.0%" in row and "11.0 / 22.0" in row and "11.0 GB" in row and row.count("✓") == 3
    assert "R1: accuracy 80.0% < 93.6%" in text
