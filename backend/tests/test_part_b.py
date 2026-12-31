"""Part B script with stand-ins for docker and nvidia-smi: order, resume, guards, rollback."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# Writes what the real containers would write, and logs every call.
DOCKER = r"""#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path
a = sys.argv[1:]; line = " ".join(a)
img = os.environ.get("RAG_BACKEND_IMAGE", "")
with open("calls.log", "a") as f: f.write(f"{img}|{os.environ.get('VLLM_MAX_NUM_SEQS','')}|{line}\n")
fail = os.environ.get("FAKE_FAIL")
if fail and re.search(fail, line): print("simulated failure"); sys.exit(1)
if a[0] == "inspect": print("sha256:old" if "{{.Image}}" in line else "healthy")
elif "ps" in a: print("api" if "--services" in a else "cid")
elif "qdrant_backup" in line and "cat" in a: print('{"collections": {}}')
elif "run" in a and "-v" in a:
    vol = dict(reversed(x.rsplit(":", 1)) for x, p in zip(a[1:], a) if p == "-v")
    def put(p, d):
        for k, v in vol.items():
            if p.startswith(k):
                q = Path(v + p[len(k):]); q.parent.mkdir(parents=True, exist_ok=True)
                q.write_text(json.dumps(d))
    lab = a[a.index("--label") + 1] if "--label" in a else ""
    rows = [{"lang": l, "question": "SECRET QUESTION", "passed": i < 3, "seconds": 1,
             "expect_not_found": i == 0, "abstained": True} for l in ("ar", "en") for i in range(4)]
    if "run_ssb_eval" in line: put(f"/eval/ssb/results/ssb_eval_{lab}.json", {"results": rows})
    if "run_inventory" in line: put(f"/eval/ssb/results/inventory_eval_{lab}.json", {"results": rows})
    if "question_bank_eval" in line:
        put(f"/eval/ssb/question_bank_derived/results/question_bank_{lab}.json",
            {"rows": rows * int(os.environ.get("FAKE_BANK", "58"))})
    if "document_eval" in line: put(a[a.index("--results") + 1], {"rows": rows})
    if "phase35.run" in line: put(a[a.index("--result") + 1], {"complete": True, "rows": [
        {"lang": l, "part": "x", "verdict": v, "passed": v == "right", "seconds": 1}
        for l in ("ar", "en") for v in ("right", "right", "asked", "wrong")]})
    if "security" in line: put("/eval/phase37/results/security_eval.json",
        {"authorization": {"a": {"unauthorized_count": 0}}, "prompt_injection_summary": {"n": 10}})
    if "phase34.load" in line:
        slow = 9.0 if "RERANKER_DEVICE=cpu" in line else 5.0
        put("/results/load.json", {"levels": [{"users": 10, "answers": 9, "errors": 0,
            "p50_s": 2.0, "p95_s": slow}], "inflight": 2, "llm": {}})
    if "documents37.run score" in line:
        name = "docpack38" if "--set docpack38" in line else "documents37"
        for kind in ("", "-compare"):
            put(f"/results/{name}/scores/{name}{kind}__p35.json", {"rows": [
                {"lang": l, "verdict": v, "passed": v == "right", "seconds": 1}
                for l in ("ar", "en") for v in ("right", "right", "right", "asked", "wrong")]})
    if "import_tests.xml" in line:
        put("/results/import_tests.xml", 0)
        q = Path(vol["/results"]) / "import_tests.xml"
        q.write_text('<testsuites><testsuite name="p" errors="0" failures="0" skipped="0" tests="7">')
    if "phase36.bench" in line: put("/results/import_speed.jsonl", {"rows": 1})
    if "benchmark report" in line: put("/eval/reports/phase34/ocr/summary.json", {"cer": 0.2})
"""


@pytest.fixture
def box(tmp_path: Path) -> Any:
    """A small copy of the installation."""
    d = tmp_path / "rag"
    for sub in ("scripts", "eval/phase34", "eval/phase35", "eval/phase37", "configs",
                "eval/documents37", "eval/docpack38",
                "data/storage", "data/tls",
                "eval/ssb/question_bank_derived/splits", "backend", "frontend"):  # fmt: skip
        (d / sub).mkdir(parents=True)
    for f in ("scripts/run_on_my_computer.sh", "scripts/gpu_mode.sh", "scripts/backup.sh",
              "scripts/secret_scan.py", "eval/phase34/part_b.py", "eval/sampling.py",
              "eval/__init__.py", "configs/tune_12gb.txt", "docker-compose.prod.yml"):  # fmt: skip
        (d / f).write_bytes((ROOT / f).read_bytes())
        (d / f).chmod(0o755)
    for p in ("scripts/secret_allowlist.txt",):
        (d / p).write_bytes((ROOT / p).read_bytes())
    rows = "".join(
        json.dumps({"id": i, "category": "c", "language": x, "question": "q"}) + "\n"
        for i in range(230) for x in ("ar", "en")
    )  # fmt: skip
    (d / "eval/ssb/questions.jsonl").write_text(rows)
    (d / "eval/ssb/question_bank_derived/splits/development_questions.jsonl").write_text(rows)
    (d / "eval/phase37/document_validation_questions_p33.jsonl").write_text(rows)
    (d / ".env").write_text(
        "COMPOSE_PROFILES=vllm\nLLM_PROVIDER=remote\nALLOW_REMOTE_MODELS=true\n"
        "LLM_BASE_URL=http://llm:8000/v1\nPOSTGRES_PASSWORD=hunter2hunter2\n"
    )
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, text in {
        "docker": DOCKER,
        "nvidia-smi": "#!/bin/sh\necho 11000\n",
        "sleep": "#!/bin/sh\nexec /bin/sleep 0.05\n",
    }.items():
        (bindir / name).write_text(text)
        (bindir / name).chmod(0o755)
    held = d / "eval/phase35/heldout_hard.yaml"
    held.write_text("[]")
    digest = hashlib.sha256(held.read_bytes()).hexdigest()
    (held.parent / "FROZEN.sha256").write_text(f"{digest}  {held.name}\n")
    for name in ("documents37", "docpack38"):
        asked = d / f"eval/{name}/questions.yaml"
        asked.write_text("[]")
        digest = hashlib.sha256(asked.read_bytes()).hexdigest()
        (asked.parent / "FROZEN.sha256").write_text(f"{digest}  {asked.name}\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q"], cwd=d, check=True)
    subprocess.run([*git, "add", "-f", "backend", "eval", "configs", "scripts"], cwd=d, check=True)
    (d / "backend/x").write_text("x")
    (d / "frontend/x").write_text("x")
    subprocess.run([*git, "add", "-A"], cwd=d, check=True)
    subprocess.run([*git, "commit", "-qm", "x"], cwd=d, check=True)

    def run(*args: str, script: str = "run_on_my_computer.sh", **env: str) -> Any:
        e = os.environ | {
            "PATH": f"{bindir}:{os.environ['PATH']}", "PART_B_YES": "1", "PART_B_MIN_GB": "0",
            "PART_B_LOAD_SECONDS": "1", "PART_B_SOAK_SECONDS": "1", "DRAIN_S": "0", **env,
        }  # fmt: skip
        e.pop("COMPOSE_FILE", None)
        return subprocess.run([f"scripts/{script}", *args], cwd=d, env=e, text=True,
                              capture_output=True, timeout=100)  # fmt: skip

    return d, run


def calls(d: Path) -> list[str]:
    return (d / "calls.log").read_text().splitlines()


def test_all_steps_then_rollback(box: Any) -> None:
    d, run = box
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    text = (d / "data/part-b/RESULTS_TO_SEND.md").read_text()
    assert "| bank | ar | 174/232" in text and "Best setting: **llm" in text
    assert text.count("| 2/4 (15%-85%) | 1 | 1 |") == 6  # three held-out parts, two languages
    assert "| documents37 | ar | 3/5" in text and "| documents37-compare | en | 3/5" in text
    assert '"tests": 7' in text and '"speed"' in text
    assert "SECRET QUESTION" not in text and "hunter2" not in text
    assert "ALLOW_REMOTE_MODELS=false" in (d / ".env").read_text()
    c = calls(d)
    # nothing is deployed: no "up" with a new image, no deletion of data
    assert not [x for x in c if " up " in x and x.split("|")[0]]
    assert not [x for x in c if "down" in x.split() or "reocr" in x or "restore" in x]
    assert "restarting" not in r.stdout
    held = [x for x in c if "phase35.run" in x]
    assert len(held) == 3 and all(
        "--fixture" in x and x.startswith("rag-backend:p35|") for x in held
    )
    asked = [x for x in c if "/eval/" in x or "-m eval" in x]  # no older version is asked anything
    assert asked and all(x.startswith("rag-backend:p35|") or "rag-backend:p35" in x for x in asked)
    n = len(c)
    assert run().returncode == 0 and len(calls(d)) == n  # finished steps are not repeated
    r = run("rollback")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ALLOW_REMOTE_MODELS=true" in (d / ".env").read_text()


def test_a_failed_step_stops_restarts_the_app_and_continues_there(box: Any) -> None:
    d, run = box
    r = run(FAKE_FAIL="run_inventory_eval")
    assert r.returncode == 1 and "STOPPED at 'test-phase35'" in r.stdout
    assert "api worker frontend" in calls(d)[-1] and " up " in calls(d)[-1]
    before = len([x for x in calls(d) if "run_ssb_eval" in x])
    assert run("test-phase35").returncode == 0
    assert len([x for x in calls(d) if "run_ssb_eval" in x]) == before  # not repeated


def test_documents_are_tested_next_to_the_data_of_the_user(box: Any) -> None:
    d, run = box
    for step in ("check", "backup", "build", "documents"):
        assert run(step).returncode == 0
    mine = [x for x in calls(d) if "documents37" in x and " run " in x and "fetch" not in x]
    assert len(mine) == 7  # tables, two folders, summaries, ship texts, questions, score
    for x in mine:
        assert "POSTGRES_DB=rag_documents37" in x and "QDRANT_COLLECTION_ALIAS=chunks37" in x
        assert "STORAGE_ROOT=/results/documents37/storage" in x
    assert "api worker frontend" in calls(d)[-1]


def test_the_document_pack_has_its_own_place_too(box: Any) -> None:
    d, run = box
    for step in ("check", "backup", "build", "documents38"):
        assert run(step).returncode == 0
    mine = [x for x in calls(d) if "docpack38" in x and " run " in x]
    assert len(mine) == 7  # tables, scans, import, summaries, questions, two scores
    for x in mine:
        assert "POSTGRES_DB=rag_docpack38" in x and "QDRANT_COLLECTION_ALIAS=chunks38" in x
        assert "STORAGE_ROOT=/results/docpack38/storage" in x
    assert "api worker frontend" in calls(d)[-1]


def test_results_of_another_version_are_not_mixed_with_new_ones(box: Any) -> None:
    d, run = box
    for step in ("check", "backup", "build", "test-phase35"):
        assert run(step).returncode == 0
    (d / "backend/x").write_text("changed")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "commit", "-qam", "y"], cwd=d, check=True)
    r = run("status")
    assert "done     backup" in r.stdout and "waiting  build" in r.stdout
    assert "waiting  test-phase35" in r.stdout and list((d / "data/part-b").glob("older-*/ssb25__*"))


def test_a_changed_held_out_file_stops_and_tuning_waits(box: Any) -> None:
    d, run = box
    for step in ("check", "backup", "build", "test-phase35"):
        assert run(step).returncode == 0
    (d / "data/part-b/src-p35/eval/phase35/heldout_hard.yaml").write_text("[1]")
    r = run("heldout")
    assert r.returncode == 1 and "a held-out file was changed" in r.stdout
    r = run("tune")
    assert r.returncode == 1 and "must be done first" in r.stdout


def test_the_bank_is_scored_on_at_least_460_questions(box: Any) -> None:
    d, run = box
    r = run(FAKE_BANK="50", PART_B_BANK="20")  # a wish for fewer is not followed
    assert r.returncode == 1 and "fewer than 460 questions of the bank were scored" in r.stdout


def test_remote_address_stops_everything(box: Any) -> None:
    d, run = box
    with (d / ".env").open("a") as f:
        f.write("ENRICH_BASE_URL=https://api.example.com/v1\n")
    r = run()
    assert r.returncode == 1 and "ENRICH_BASE_URL is not a local address" in r.stdout
    assert "example.com" not in r.stdout


def test_gpu_mode_returns_to_chat_after_a_crash(box: Any) -> None:
    d, run = box
    r = run("ingest", script="gpu_mode.sh", FAKE_FAIL="read-scans")
    assert r.returncode == 1 and "chat is open" in r.stdout
    order = [
        x for x in calls(d) if "maintenance" in x or "stop" in x or "up -d" in x or "scans" in x
    ]
    marks = [next(k for k in ("maintenance on", "stop", "read-scans", "up -d", "maintenance off")
                  if k in x) for x in order]  # fmt: skip
    assert marks == ["maintenance on", "stop", "read-scans", "up -d", "maintenance off"]


def test_chat_stays_paused_when_the_model_does_not_start(box: Any) -> None:
    d, run = box
    (d.parent / "bin/docker").write_text(DOCKER.replace('"healthy"', '"unhealthy"'))
    r = run("chat", script="gpu_mode.sh", LLM_START_TIMEOUT="0")
    assert r.returncode == 1 and "Chat stays paused" in r.stdout
    assert not [x for x in calls(d) if "maintenance off" in x]


def test_load_counts_waiting_in_line_as_time() -> None:
    import time
    from types import SimpleNamespace

    from eval.phase34.load import drive

    def answer(q: str) -> Any:
        time.sleep(0.05)
        return SimpleNamespace(error=None)

    out = drive(answer, ["q"], users=8, seconds=0.6, inflight=1, think=0.01)
    assert out["errors"] == 0 and out["p95_s"] >= 0.2


def test_held_out_questions_use_the_invented_ships_only() -> None:
    from types import SimpleNamespace

    from app.understanding import service
    from eval.phase35 import run as r35

    before = service.open_store, service.ssb_role_ids
    pipe = SimpleNamespace(retriever=SimpleNamespace(search=None))
    try:
        with r35.fixture_store() as store:
            r35.use_fixture(pipe, store)
            with service.open_store(None, [1], None) as got:
                assert got.rows("SELECT count(*) n FROM tracked")[0]["n"] > 0
            assert pipe.retriever.search("q", [1], top_k=3).hits == []
    finally:
        service.open_store, service.ssb_role_ids = before
