"""Phase 34 API: quality page, review list, progress events, maintenance message."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from app.core import maintenance, progress
from tests.test_api import Env, _ask, env  # noqa: F401 - fixture


def _down(env: Env) -> str:  # noqa: F811
    ans = dict(_ask(env, "chat", "What is the leave notice?"))["answer"]
    env.client.put(f"/api/messages/{ans['id']}/feedback", json={"rating": -1, "comment": "wrong"},
                   headers=env.h("chat"))  # fmt: skip
    return str(ans["id"])


def test_quality_page_and_who_may_see_it(env: Env) -> None:  # noqa: F811
    _down(env)
    c = env.client
    assert c.get("/api/admin/quality", headers=env.h("chat")).status_code == 403
    d = c.get("/api/admin/quality", headers=env.h("root")).json()
    assert d["languages"]["en"]["questions"] == 1 and d["languages"]["en"]["disliked"] == 1.0
    assert d["failed"][0]["why"] == "disliked"
    assert d["failed"][0]["question"] == "What is the leave notice?"
    assert d["low_confidence_pages"] == []


def test_review_needs_a_person_and_leaves_the_list(env: Env) -> None:  # noqa: F811
    mid = _down(env)
    c, h = env.client, env.h("root")
    assert c.get("/api/admin/review", headers=env.h("chat")).status_code == 403
    rows = c.get("/api/admin/review", headers=h).json()
    assert [r["message_id"] for r in rows] == [mid] and rows[0]["comment"] == "wrong"
    url = f"/api/admin/review/{mid}/confirm"
    assert c.post(url, json={"meaning": {}}, headers=env.h("chat")).status_code == 403
    assert c.post(url, json={"meaning": {"domain": "nonsense"}}, headers=h).status_code == 422
    assert len(c.get("/api/admin/review", headers=h).json()) == 1  # still waiting
    r = c.post(url, json={"meaning": {"domain": "documents"}}, headers=h)
    assert r.status_code == 200 and r.json() == {"result": "added"}, r.text
    assert c.get("/api/admin/review", headers=h).json() == []
    stored = env.settings.storage_root / "understanding" / "verified_examples.jsonl"
    assert json.loads(stored.read_text("utf-8"))["m"]["domain"] == "documents"


def test_progress_and_finished_parts_are_streamed(env: Env, monkeypatch: Any) -> None:  # noqa: F811
    real = env.pipeline.answer

    def slow(*a: Any, **k: Any) -> Any:
        progress.report("understanding")
        progress.report("part", n=1, of=2, question="a?", text="first [1].")
        return real(*a, **k)

    monkeypatch.setattr(env.pipeline, "answer", slow)
    ev = _ask(env, "chat", "What is the leave notice?")
    steps = [d for e, d in ev if e == "progress"]
    assert [s["stage"] for s in steps] == ["understanding", "part"]
    assert steps[1]["text"] == "first [1]."
    assert [e for e, _ in ev][-2:] == ["answer", "done"]


def test_maintenance_message(env: Env) -> None:  # noqa: F811
    root = env.settings.storage_root
    maintenance.start(root, "reading scanned pages", "2026-12-27T10:00:00Z")
    r = env.client.post("/api/chat", json={"question": "hi"}, headers=env.h("chat"))
    assert r.status_code == 503 and r.json()["detail"] == "maintenance"
    (root / maintenance.FILE).write_text("broken")
    assert maintenance.state(root) == {}
    maintenance.stop(root)
    assert "answer" in dict(_ask(env, "chat", "What is the leave notice?"))


def test_confirmed_examples_are_used_without_a_restart(tmp_path: Any) -> None:
    from app.understanding.examples import BANK
    from app.understanding.service import Understanding

    extra = tmp_path / "v.jsonl"
    u = Understanding(SimpleNamespace(name="x"), None, None, None, extra_examples=extra)  # type: ignore[arg-type]
    n = len(u.parser.examples.examples)
    extra.write_text(BANK.read_text("utf-8").splitlines()[0] + "\n", "utf-8")
    u.reload_examples()
    extra.write_text("\n".join(BANK.read_text("utf-8").splitlines()[:2]) + "\n", "utf-8")
    u.reload_examples()
    assert len(u.parser.examples.examples) == n + 2
