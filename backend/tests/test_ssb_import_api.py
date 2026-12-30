"""The admin page's buttons on the real database: who may use them, and one whole import."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import text

from app.db.models import IngestRun
from app.db.session import get_engine, session_scope
from app.ssb_import import schedule as plans
from app.ssb_import.history import History
from app.ssb_import.run import SOURCE, set_value
from eval.phase36.fake_source import CONFIG, PASSWORD, USER, World, serve
from tests.test_api import Env, _audit, env  # noqa: F401 - fixture

BASE = "/api/admin/ssb-import"


@pytest.fixture
def web(env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Env]:  # noqa: F811
    s = env.settings
    with session_scope(s) as db:
        db.execute(text("DELETE FROM ingest_runs WHERE source = :s"), {"s": SOURCE})
        db.execute(text("DELETE FROM documents WHERE document_key LIKE 'ssb:table:%'"))
    config = tmp_path / "source.yaml"
    config.write_text(yaml.safe_dump(CONFIG), "utf-8")
    # the import is a process of its own and reads the same environment as the API
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "storage"))
    monkeypatch.setenv("SSB_IMPORT_CONFIG", str(config))
    monkeypatch.setenv("SSB_SOURCE_USER", USER)
    monkeypatch.setenv("SSB_SOURCE_PASSWORD", PASSWORD)
    monkeypatch.setattr(s, "storage_root", tmp_path / "storage")
    (tmp_path / "storage").mkdir(exist_ok=True)
    with serve(World(ships=4, days=6)) as url:
        monkeypatch.setenv("SSB_SOURCE_URL", url)
        s.ssb = type(s.ssb)()
        yield env


def _put(web: Env, **body: Any) -> Any:
    return web.client.put(f"{BASE}/schedule", json=body, headers=web.h("root"))


def _alive(web: Env) -> None:
    with session_scope(web.settings) as db:
        set_value(db, plans.HEARTBEAT_KEY, datetime.now(UTC).isoformat())


def _ran(web: Env, state: str = "done", **stats: Any) -> None:
    now = datetime.now(UTC)
    with session_scope(web.settings) as db:
        end = None if state == "running" else now
        said = {"state": state, "kind": "manual"} | stats
        db.add(IngestRun(started_at=now, finished_at=end, source=SOURCE, stats=said))


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", ""), ("put", "/schedule"), ("post", "/start"), ("post", "/cancel"),
        ("post", "/pause"), ("post", "/resume"), ("post", "/test"), ("post", "/undo"),
        ("put", "/retention"),
    ],
)  # fmt: skip
def test_only_administrators(web: Env, method: str, path: str) -> None:
    body = {"json": {"on": True}} if method == "put" else {}
    call = getattr(web.client, method)
    for user in ("boss", "up", "chat", "aud"):
        assert call(BASE + path, headers=web.h(user), **body).status_code == 403
    assert call(BASE + path, **body).status_code == 401
    assert web.client.get(BASE, headers=web.h("root")).json()["schedule"]["on"] is False


def test_the_schedule_is_checked_stored_and_audited(web: Env) -> None:
    first = web.client.get(BASE, headers=web.h("root")).json()
    assert (first["schedule"]["every_minutes"], first["next_planned"]) == (360, None)
    r = _put(web, on=True, every_minutes=60)
    planned = datetime.fromisoformat(r.json()["next_planned"])
    assert timedelta(minutes=59) < planned - datetime.now(UTC) <= timedelta(minutes=60)
    _ran(web, seconds=4000, first=False)
    r = _put(web, on=True, every_minutes=60)
    assert (r.status_code, r.json()["detail"]) == (422, "schedule_too_short:4000")
    r = _put(web, on=True, kind="at", times=["06:00", "06:30"])
    assert r.json()["detail"] == "schedule_too_short:4000"
    assert _put(web, on=True, kind="at", times=["6h"]).json()["detail"].startswith("schedule_wrong")
    assert _put(web, on=True, kind="at", times=["06:00", "18:00"]).status_code == 200
    paused = web.client.post(f"{BASE}/pause", headers=web.h("root")).json()
    assert paused["schedule"]["paused"] and paused["next_planned"] is None
    assert web.client.post(f"{BASE}/resume", headers=web.h("root")).json()["next_planned"]
    log = _audit(web.settings, "ssb_import_schedule_changed")
    assert [x.username for x in log] == ["root", "root"]
    assert log[-1].details["to"]["times"] == ["06:00", "18:00"]


def test_import_now_starts_only_one(web: Env) -> None:
    def press() -> Any:
        return web.client.post(f"{BASE}/start", headers=web.h("root"))

    assert press().json()["detail"] == "scheduler_off"
    _alive(web)
    assert press().status_code == 202
    assert (press().status_code, press().json()["detail"]) == (409, "already_running")
    assert web.client.post(f"{BASE}/cancel", headers=web.h("root")).json()["requested"] is False
    _ran(web, "running")
    assert press().status_code == 409
    assert web.client.post(f"{BASE}/cancel", headers=web.h("root")).status_code == 200


def test_one_whole_import_from_the_button_to_the_undo(web: Env) -> None:
    root = web.h("root")
    test = web.client.post(f"{BASE}/test", headers=root).json()
    assert test["ok"] and len(test["tables"][0]["rows"][0]) == len(test["tables"][0]["columns"])
    history = History(web.settings.storage_root)
    assert history.current_name() == ""
    scheduler = plans.Scheduler(get_engine(web.settings), history.root)
    seen = set()
    for _ in range(2):  # the second one brings nothing new
        scheduler.tick()
        assert web.client.post(f"{BASE}/start", headers=root).status_code == 202
        end = time.monotonic() + 150
        while time.monotonic() < end:
            scheduler.tick()
            s = web.client.get(BASE, headers=root).json()
            seen.add(s["running"])
            if not s["running"] and not s["requested"] and scheduler.job is None:
                break
            time.sleep(0.2)
    assert seen == {True, False}
    a, b = s["runs"][:2]
    assert (a["state"], b["state"], a["by"], a["kind"]) == ("done", "done", "root", "manual")
    assert b["tables"]["positions"]["added"] > 400 and a["tables"]["positions"]["added"] == 0
    assert s["rows"]["positions"] == b["tables"]["positions"]["added"]
    assert s["data_until"].startswith("2026-11-0") and s["data_bytes"] > 0 and s["can_undo"]
    _put(web, on=True)
    undone = web.client.post(f"{BASE}/undo", headers=root).json()
    assert undone["schedule"]["paused"] and undone["can_undo"] is False
    assert web.client.post(f"{BASE}/undo", headers=root).json()["detail"] == "nothing_to_undo"
    # the tables exist as documents now, and the documents page can show them
    docs = web.client.get("/api/documents?limit=100", headers=root)
    assert docs.status_code == 200
    everything = json.dumps([s, test, docs.json()])
    assert PASSWORD not in everything and "127.0.0.1" not in everything
    page = web.client.get("/api/admin/audit?limit=200", headers=root).json()
    actions = {x["action"] for x in page["items"]}
    assert {"ssb_import_requested", "ssb_import_done", "ssb_import_undone"} <= actions


def test_warnings_and_retention(web: Env) -> None:
    root = web.h("root")
    _ran(web, "failed", error="source_off")
    assert "failed" in web.client.get(BASE, headers=root).json()["warnings"]
    r = web.client.put(f"{BASE}/retention", json={"months": 12}, headers=root).json()
    assert r["retention_months"] == 12
    r = web.client.put(f"{BASE}/retention", json={"months": None}, headers=root).json()
    assert r["retention_months"] is None
    bad = web.client.put(f"{BASE}/retention", json={"months": 0}, headers=root)
    assert bad.status_code == 422


def test_answers_warn_only_while_a_schedule_is_on(web: Env) -> None:
    from types import SimpleNamespace

    from app.understanding.service import Understanding

    old = SimpleNamespace(imported=True, until=datetime(2026, 11, 1))
    uploaded = SimpleNamespace(imported=False, until=datetime(2026, 11, 1))
    new = SimpleNamespace(imported=True, until=datetime.now(UTC).replace(tzinfo=None))

    def late(store: Any) -> bool:
        with session_scope(web.settings) as db:
            return Understanding._is_late(db, store)

    assert not late(old)
    _put(web, on=True, every_minutes=60)
    assert late(old) and not late(new) and not late(uploaded)
    web.client.post(f"{BASE}/pause", headers=web.h("root"))
    assert not late(old)


def test_a_document_and_a_delivery_at_the_same_time(web: Env, tmp_path: Path) -> None:
    """Neither waits for the other, and a delivery makes no work for the document worker."""
    import threading

    from sqlalchemy import func, select

    from app.db.models import DocumentVersion, VersionStatus
    from app.ssb_import.run import import_ssb
    from tests.test_ingestion_foundation import _file, _pipeline, _register, _stages

    s, queued = web.settings, len(web.enqueued)

    def versions() -> int:
        with session_scope(s) as db:
            return db.scalar(select(func.count()).select_from(DocumentVersion)) or 0

    before = versions()
    inside, go_on = threading.Event(), threading.Event()
    result: dict[str, Any] = {}

    def deliver() -> None:
        def wait() -> None:
            inside.set()
            go_on.wait(60)

        result.update(import_ssb(s, before_publish=wait))

    t = threading.Thread(target=deliver)
    t.start()
    assert inside.wait(60)  # all rows are merged, nothing is published yet
    r = _register(s, _file(tmp_path, "note.txt", "a normal document"), "note-during-import")
    assert _pipeline(s, _stages()).run(r.version_id) is VersionStatus.READY
    go_on.set()
    t.join(60)
    assert result["state"] == "done"
    assert versions() == before + 1 and len(web.enqueued) == queued  # only the normal document

    # the other way round: a delivery while a document is being read
    reading, read_on = threading.Event(), threading.Event()
    stages = _stages()
    parse = stages[0].run

    def slow(*a: Any, **kw: Any) -> Any:
        reading.set()
        read_on.wait(60)
        return parse(*a, **kw)

    stages[0].run = slow  # type: ignore[method-assign]
    r2 = _register(s, _file(tmp_path, "scan.txt", "a long scan"), "scan-during-import")
    done: list[Any] = []
    t2 = threading.Thread(target=lambda: done.append(_pipeline(s, stages).run(r2.version_id)))
    t2.start()
    assert reading.wait(60)
    assert import_ssb(s)["state"] == "done"
    read_on.set()
    t2.join(60)
    assert done == [VersionStatus.READY]
