"""Phase 2 step 1: storage, status machine, registration/versioning, resumable pipeline.

Pipeline tests use small stub stages to exercise orchestration (resume, idempotency,
failure handling); real parsing stages are tested in their own modules.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db.models import DocumentVersion, IngestJob, Unit, UnitType, VersionStatus
from app.db.session import get_engine, session_scope
from app.ingestion.pipeline import IngestionError, Pipeline, StageContext, Throttle
from app.ingestion.stages.finalize import FinalizeStage
from app.ingestion.status import InvalidTransitionError, set_status
from app.services.documents import RegisterOutcome, register_file
from app.services.storage import LocalStorage, original_key, sha256_file
from app.workers.jobs import in_window

# ----------------------------------------------------------------------------- unit tests


def test_storage_roundtrip_and_guards(tmp_path: Path) -> None:
    st = LocalStorage(tmp_path / "s")
    src = tmp_path / "a.txt"
    src.write_text("سلام", "utf-8")
    key = st.put_file(src, original_key(sha256_file(src), ".TXT"))
    assert key.endswith(".txt") and st.local_path(key).read_text("utf-8") == "سلام"
    with pytest.raises(ValueError, match="escapes"):
        st.put_bytes(b"x", "../evil")
    with pytest.raises(ValueError, match="immutable"):
        st.delete_prefix("originals")
    st.put_bytes(b"x", "derived/v1/p1.md")
    st.delete_prefix("derived/v1")
    assert not st.exists("derived/v1/p1.md")


def test_status_machine() -> None:
    v = DocumentVersion(status=VersionStatus.UPLOADED)
    for s in ("parsing", "ocr", "chunking", "embedding", "ready", "parsing"):
        set_status(v, VersionStatus(s))
    set_status(v, VersionStatus.PARSING)  # same state: no-op
    with pytest.raises(InvalidTransitionError):
        set_status(v, VersionStatus.READY)  # cannot skip chunking/embedding
    set_status(v, VersionStatus.FAILED, "corrupt")
    assert v.status_reason == "corrupt" and v.processed_at is not None


@pytest.mark.parametrize(
    ("now", "window", "inside"),
    [
        ("23:30", "22:00-06:00", True),
        ("05:59", "22:00-06:00", True),
        ("12:00", "22:00-06:00", False),
        ("13:00", "12:00-14:00", True),
        ("14:00", "12:00-14:00", False),
    ],
)
def test_night_window(now: str, window: str, inside: bool) -> None:
    assert in_window(datetime.fromisoformat(f"2026-12-01T{now}"), window) is inside


def test_throttle_waits_while_chat_busy() -> None:
    loads = iter([12, 9, 3])

    class Gauge:
        def chat_inflight(self) -> int:
            return next(loads)

    slept: list[float] = []
    t = Throttle(Gauge(), threshold=8, poll_s=1.5, sleep=slept.append)
    assert t.wait() == 3.0 and slept == [1.5, 1.5]
    assert Throttle(None, 8).wait() == 0.0


# ----------------------------------------------------------------------- integration tests


def _file(tmp_path: Path, name: str, content: str) -> Path:
    p = tmp_path / "in" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, "utf-8")
    return p


def _register(settings: Any, path: Path, key: str) -> Any:
    with session_scope(settings) as s:
        return register_file(
            s,
            LocalStorage(settings.storage_root),
            path,
            document_key=key,
            title=path.name,
            role_names=["chat_user"],
            create_roles=True,
        )


def test_register_dedupe_and_versions(db_settings: Any, tmp_path: Path) -> None:
    r1 = _register(db_settings, _file(tmp_path, "p_v1.txt", "v1"), "policy")
    dup = _register(db_settings, _file(tmp_path, "copy.txt", "v1"), "other-key")
    r2 = _register(db_settings, _file(tmp_path, "p_v2.txt", "v2"), "policy")
    assert r1.outcome is RegisterOutcome.NEW_DOCUMENT
    assert dup.outcome is RegisterOutcome.DUPLICATE and dup.version_id == r1.version_id
    assert r2.outcome is RegisterOutcome.NEW_VERSION and r2.version_no == 2
    assert r2.document_id == r1.document_id
    with session_scope(db_settings) as s:
        versions = s.scalars(select(DocumentVersion)).all()
        assert len(versions) == 2
        assert not any(v.is_latest for v in versions)  # nothing promoted before processing


class _Stage:
    """Stub stage recording calls; can fail or 'crash' on demand."""

    def __init__(self, name: str, status: VersionStatus | None = None) -> None:
        self.name, self.status = name, status
        self.runs = 0
        self.resets = 0
        self.fail: BaseException | None = None

    def reset(self, ctx: StageContext) -> None:
        self.resets += 1
        if self.name == "parse":
            ctx.session.query(Unit).filter(Unit.version_id == ctx.version.id).delete()

    def run(self, ctx: StageContext) -> None:
        self.runs += 1
        if self.fail is not None:
            raise self.fail
        if self.status is not None:
            set_status(ctx.version, self.status)
        if self.name == "parse":
            ctx.session.add(
                Unit(version_id=ctx.version.id, ordinal=1, unit_type=UnitType.TEXT, markdown="x")
            )


def _pipeline(settings: Any, stages: list[Any]) -> Pipeline:
    return Pipeline(
        stages,
        settings,
        LocalStorage(settings.storage_root),
        sessionmaker(bind=get_engine(settings), expire_on_commit=False),
    )


def _stages() -> list[Any]:
    return [
        _Stage("parse", VersionStatus.PARSING),
        _Stage("chunk", VersionStatus.CHUNKING),
        _Stage("embed", VersionStatus.EMBEDDING),
        FinalizeStage(),
    ]


def test_pipeline_success_and_promotion(db_settings: Any, tmp_path: Path) -> None:
    r1 = _register(db_settings, _file(tmp_path, "a1.txt", "one"), "doc")
    r2 = _register(db_settings, _file(tmp_path, "a2.txt", "two"), "doc")
    assert _pipeline(db_settings, _stages()).run(r1.version_id) is VersionStatus.READY
    assert _pipeline(db_settings, _stages()).run(r2.version_id) is VersionStatus.READY
    with session_scope(db_settings) as s:
        latest = {v.version_no: v.is_latest for v in s.scalars(select(DocumentVersion))}
    assert latest == {1: False, 2: True}
    # Re-processing the OLD version must not steal "latest" back.
    with session_scope(db_settings) as s:
        job = s.scalar(select(IngestJob).where(IngestJob.version_id == r1.version_id))
        assert job is not None
        job.completed_stage = None
    _pipeline(db_settings, _stages()).run(r1.version_id)
    with session_scope(db_settings) as s:
        latest = {v.version_no: v.is_latest for v in s.scalars(select(DocumentVersion))}
    assert latest == {1: False, 2: True}


def test_pipeline_resumes_after_crash(db_settings: Any, tmp_path: Path) -> None:
    r = _register(db_settings, _file(tmp_path, "b.txt", "crash"), "crashy")
    stages = _stages()
    stages[2].fail = KeyboardInterrupt()  # BaseException: simulates a killed worker
    with pytest.raises(KeyboardInterrupt):
        _pipeline(db_settings, stages).run(r.version_id)
    with session_scope(db_settings) as s:
        job = s.scalar(select(IngestJob).where(IngestJob.version_id == r.version_id))
        assert job is not None and job.completed_stage == "chunk"
    stages[2].fail = None
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.READY
    assert (stages[0].runs, stages[1].runs, stages[2].runs) == (1, 1, 2)
    with session_scope(db_settings) as s:
        assert s.query(Unit).filter(Unit.version_id == r.version_id).count() == 1


def test_pipeline_failure_is_recorded_and_retry_starts_over(
    db_settings: Any, tmp_path: Path
) -> None:
    r = _register(db_settings, _file(tmp_path, "c.txt", "bad"), "bad")
    stages = _stages()
    stages[0].fail = IngestionError("password-protected PDF")
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.FAILED
    with session_scope(db_settings) as s:
        v = s.get(DocumentVersion, r.version_id)
        assert v is not None and v.status_reason == "password-protected PDF"
    stages[0].fail = None
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.READY
    with session_scope(db_settings) as s:
        assert s.query(Unit).filter(Unit.version_id == r.version_id).count() == 1


def test_unexpected_error_marked_internal(db_settings: Any, tmp_path: Path) -> None:
    r = _register(db_settings, _file(tmp_path, "d.txt", "boom"), "boom")
    stages = _stages()
    stages[1].fail = ZeroDivisionError("x")
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.FAILED
    with session_scope(db_settings) as s:
        v = s.get(DocumentVersion, r.version_id)
        assert v is not None and (v.status_reason or "").startswith("internal error")


def test_finalize_refuses_incomplete_pipeline(db_settings: Any, tmp_path: Path) -> None:
    r = _register(db_settings, _file(tmp_path, "e.txt", "short"), "short")
    stages = [_Stage("parse", VersionStatus.PARSING), FinalizeStage()]
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.FAILED


def test_needs_review_when_units_flagged(db_settings: Any, tmp_path: Path) -> None:
    r = _register(db_settings, _file(tmp_path, "f.txt", "flag"), "flag")

    class Flag(_Stage):
        def run(self, ctx: StageContext) -> None:
            super().run(ctx)
            ctx.session.add(
                Unit(
                    version_id=ctx.version.id, ordinal=2, unit_type=UnitType.PAGE, needs_review=True
                )
            )

    stages = _stages()
    stages[1] = Flag("chunk", VersionStatus.CHUNKING)
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.NEEDS_REVIEW
    with session_scope(db_settings) as s:
        v = s.get(DocumentVersion, r.version_id)
        assert v is not None and "1 of 2" in (v.status_reason or "") and v.is_latest


def test_cli_enqueues_once_per_version(
    db_settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from redis import Redis
    from redis.exceptions import ConnectionError as RedisConnectionError

    from app.cli import main
    from app.workers.jobs import ingest_queue

    try:
        Redis.from_url(db_settings.redis_url).ping()
    except RedisConnectionError:
        pytest.skip("Redis not reachable")
    queue = ingest_queue(db_settings)
    queue.empty()
    folder = tmp_path / "in" / "docs"
    _file(tmp_path, "docs/a.txt", "alpha")
    _file(tmp_path, "docs/sub/b.txt", "beta")
    _file(tmp_path, "docs/sub/b_copy.txt", "beta")  # duplicate content
    monkeypatch.setenv("STORAGE_ROOT", str(db_settings.storage_root))
    assert main(["ingest", str(folder), "--create-roles"]) == 0
    assert queue.count == 2
    ids = sorted(j.id for j in queue.jobs)
    assert all(i.startswith("ingest-") for i in ids)
    with session_scope(db_settings) as s:
        assert {v.file_name for v in s.scalars(select(DocumentVersion))} == {"a.txt", "b.txt"}
    queue.empty()


def test_migrations_downgrade_and_upgrade(db_settings: Any) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db.session import get_engine

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[1] / "app" / "db" / "migrations")
    )
    command.downgrade(cfg, "base")
    assert "documents" not in inspect(get_engine(db_settings)).get_table_names()
    command.upgrade(cfg, "head")
    assert "documents" in inspect(get_engine(db_settings)).get_table_names()
    # tables were recreated: pooled connections hold prepared plans for the old ones
    get_engine(db_settings).dispose()


def test_parse_stage_persists_units(db_settings: Any, tmp_path: Path) -> None:
    from app.db.models import ExtractionAttempt
    from app.ingestion.stages.parse import ParseStage

    src = tmp_path / "in" / "notes.md"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("# دليل\n\nمقدمة\n\n## القسم الأول\n\nنص القسم\n", "utf-8")
    r = _register(db_settings, src, "guide")
    stage = ParseStage()
    pipe = _pipeline(db_settings, [stage])
    pipe.run(r.version_id)
    pipe2 = _pipeline(db_settings, [stage])  # second run: reset makes it idempotent
    with session_scope(db_settings) as s:
        job = s.scalar(select(IngestJob).where(IngestJob.version_id == r.version_id))
        assert job is not None
        job.completed_stage = None
    pipe2.run(r.version_id)
    with session_scope(db_settings) as s:
        units = s.query(Unit).filter(Unit.version_id == r.version_id).order_by(Unit.ordinal).all()
        assert [u.heading_path for u in units] == ["دليل", "دليل > القسم الأول"]
        assert units[1].blocks[0]["kind"] == "heading" and "نص القسم" in units[1].markdown
        assert units[1].line_start == 5
        v = s.get(DocumentVersion, r.version_id)
        assert v is not None and v.status is VersionStatus.PARSING and v.unit_count == 2
        assert s.query(ExtractionAttempt).count() == 2
