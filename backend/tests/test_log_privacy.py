"""Logs never contain document text, questions or answers (only IDs, timings, errors).

Canary strings are put into a document, a question, an answer, an evaluation item, a
search query and into errors raised along those paths; every log line produced at DEBUG
level (the most verbose) is captured through the production logging setup and must not
contain any of them, while the IDs and error types that make logs useful must be there.
"""

from __future__ import annotations

import io
import logging
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from app.core.logging import configure_logging, scrub
from app.generation.pipeline import Answer, SourceRef
from tests.test_api import Env, env  # noqa: F401  (fixture)

DOC = "ZQXDOCCANARY confidential salary figures for the board"
DOC_AR = "تفاصيل الرواتب السرية للمجلس كناريوثيقة"
QUESTION = "ZQXQUESTIONCANARY what is the merger price"
QUESTION_AR = "ما سعر الاندماج السري كناريسؤال"
ANSWER = "ZQXANSWERCANARY the merger price is 4.2 billion [1]."
CANARIES = [
    "ZQXDOCCANARY",
    "ZQXQUESTIONCANARY",
    "ZQXANSWERCANARY",
    "كناريوثيقة",
    "كناريسؤال",
    "merger price",
    "salary figures",
]


@pytest.fixture
def logs() -> Iterator[io.StringIO]:
    configure_logging("DEBUG", json_output=True)
    buf = io.StringIO()
    handler = logging.getLogger().handlers[0]
    assert isinstance(handler, logging.StreamHandler)
    handler.setStream(buf)
    yield buf
    configure_logging("INFO", json_output=True)


def _clean(out: str) -> None:
    leaked = [c for c in CANARIES if c in out]
    assert not leaked, f"content leaked into logs: {leaked}\n{out[-3000:]}"


def test_scrub_rules() -> None:
    assert "secret words here" not in scrub("failed on 'secret words here'")
    assert "[ar-text]" in scrub("bad value: تفاصيل الرواتب السرية")
    assert scrub("GET /api/documents?q=salary HTTP/1.1") == "GET /api/documents HTTP/1.1"
    assert len(scrub("x" * 5000)) <= 301


def test_api_flows_log_no_content(env: Env, logs: io.StringIO, tmp_path: Path) -> None:  # noqa: F811
    c = env.client

    def answer(question: str, role_ids: list[int], history: Any = None, prev: Any = None) -> Answer:
        if "explode" in question:
            raise RuntimeError(f"model failed on '{question}' with context {DOC!r}")
        src = SourceRef(
            n=1,
            kind="section",
            file_name="board.txt",
            version_id=str(uuid.uuid4()),
            document_id=str(uuid.uuid4()),
            text=DOC,
        )
        return Answer(
            question, question, "en", "fact", ANSWER, False, [src], [1], timings_ms={"total": 12.0}
        )

    env.pipeline.answer = answer  # type: ignore[method-assign]
    # upload a document containing the canary text
    r = c.post(
        "/api/documents",
        files=[("files", ("board.txt", f"{DOC}\n{DOC_AR}".encode(), "text/plain"))],
        headers=env.h("up"),
    )
    assert r.status_code == 201
    # questions (English, Arabic), a failing answer, a search with the canary in the query
    for q in (QUESTION, QUESTION_AR, f"{QUESTION} explode"):
        assert c.post("/api/chat", json={"question": q}, headers=env.h("chat")).status_code == 200
    c.get(f"/api/documents?q={QUESTION}", headers=env.h("chat"))
    c.post("/api/auth/login", json={"username": "chat", "password": QUESTION})  # failed login
    # an evaluation run whose question and expected answer are canaries
    body = {
        "name": "x",
        "items": [
            {"question": QUESTION, "must_contain": [ANSWER]},
            {"question": f"{QUESTION_AR} explode", "expected_answer": DOC},
        ],
    }
    sid = c.post("/api/eval/sets", json=body, headers=env.h("root")).json()["id"]
    c.post(f"/api/eval/sets/{sid}/runs", headers=env.h("root"))
    # uvicorn-style access log line with the query string
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', "10.0.0.5", "GET", f"/api/documents?q={QUESTION}", "1.1", 200
    )
    out = logs.getvalue()
    _clean(out)
    assert "RuntimeError" in out  # errors stay diagnosable: type + frames
    assert '"logger": "app.services.evaluation"' in out


def test_ingestion_and_sql_errors_log_no_content(
    db_settings: Any, logs: io.StringIO, tmp_path: Path
) -> None:
    from app.db.models import DocumentVersion
    from app.db.session import get_engine, session_scope
    from app.ingestion.pipeline import StageContext
    from app.ingestion.stages.parse import ParseStage
    from app.ingestion.stages.quality import QualityStage
    from app.services.documents import register_file
    from app.services.storage import LocalStorage

    src = tmp_path / "secret.txt"
    src.write_text(f"{DOC}\n\n{DOC_AR}\n", "utf-8")
    storage = LocalStorage(db_settings.storage_root)
    with session_scope(db_settings) as s:
        res = register_file(
            s,
            storage,
            src,
            document_key="k",
            title="secret",
            role_names=["chat_user"],
            create_roles=True,
        )
        v = s.get(DocumentVersion, res.version_id)
        assert v is not None
        ctx = StageContext(s, db_settings, storage, v)
        ParseStage().run(ctx)
        QualityStage(lambda: None, lambda: None).run(ctx)  # type: ignore[arg-type,return-value]
    # a database error whose parameters are document text
    log = logging.getLogger("app.test")
    try:
        with get_engine(db_settings).begin() as conn:
            conn.execute(text("INSERT INTO roles (id, name) VALUES (:i, :n)"), {"i": "x", "n": DOC})
    except Exception:
        log.exception("insert failed", extra={"version_id": str(res.version_id)})
    log.warning(
        "enrichment call failed",
        extra={"reason": f"HTTP 400: prompt '{DOC}' too long", "question": QUESTION, "text": DOC},
    )
    out = logs.getvalue()
    _clean(out)
    assert str(res.version_id) in out
    assert "DataError" in out or "StatementError" in out
