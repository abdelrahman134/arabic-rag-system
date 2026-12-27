"""Scan reading while the LLM is off the GPU: cache only, resumable, nothing live changes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from app.db.models import DocumentVersion, IngestJob, VersionStatus
from app.db.session import get_engine, session_scope
from app.ingestion.fingerprint import settings_hash
from app.ingestion.model_cache import CachedOCR
from app.ingestion.ocr import OCRResult
from app.ingestion.read_scans import _Overlay, read_version, waiting_versions
from app.services.storage import LocalStorage
from tests.test_ingestion_foundation import _file, _pipeline, _register, _stages


class _Pages:
    """A stage that reads three page images and changes the version, like the quality stage."""

    name = "quality"

    def __init__(self, ocr: Any) -> None:
        self.ocr = ocr

    def reset(self, ctx: Any) -> None:
        ctx.storage.delete_prefix(f"derived/{ctx.version.id}")

    def run(self, ctx: Any) -> None:
        ctx.version.status_reason = "changed"
        ctx.session.flush()
        ctx.storage.put_bytes(b"new", f"derived/{ctx.version.id}/p1.png")
        for i in range(3):
            self.ocr.read(Image.new("L", (30, 30), i))


class _Engine:
    name = "fake"

    def __init__(self, fail_at: int = 99) -> None:
        self.calls, self.fail_at = 0, fail_at

    def read(self, image: Any) -> OCRResult:
        if self.calls == self.fail_at:
            raise RuntimeError("power cut")
        self.calls += 1
        return OCRResult("text", "fake", 0.1)


def test_reading_continues_after_a_crash_and_changes_nothing(
    db_settings: Any, tmp_path: Path
) -> None:
    vid = _register(db_settings, _file(tmp_path, "scan.pdf", "one"), "scan").version_id
    live = LocalStorage(db_settings.storage_root)
    live.put_bytes(b"old", f"derived/{vid}/p1.png")
    engine = get_engine(db_settings)
    with session_scope(db_settings) as s:
        assert [i for i, _ in waiting_versions(s)] == [vid]
    first = _Engine(fail_at=2)
    try:
        read_version(engine, db_settings, vid, lambda: None,  # type: ignore[arg-type,return-value]
                     [_Pages(CachedOCR(first, db_settings))])  # type: ignore[arg-type]
        raise AssertionError("the crash was swallowed")
    except RuntimeError:
        pass
    second = _Engine()
    read_version(engine, db_settings, vid, lambda: None,  # type: ignore[arg-type,return-value]
                 [_Pages(CachedOCR(second, db_settings))])  # type: ignore[arg-type]
    assert (first.calls, second.calls) == (2, 1)  # two pages were kept
    with session_scope(db_settings) as s:
        v = s.get(DocumentVersion, vid)
        assert v is not None and v.status is VersionStatus.UPLOADED and v.status_reason != "changed"
        assert s.query(IngestJob).count() == 0
    assert live.local_path(f"derived/{vid}/p1.png").read_bytes() == b"old"


def test_overlay_never_deletes_the_real_files(tmp_path: Path) -> None:
    base = LocalStorage(tmp_path / "live")
    base.put_bytes(b"x", "derived/a/b")
    o = _Overlay(tmp_path / "tmp", base)
    o.delete_prefix("derived/a")
    assert o.local_path("derived/a/b").read_bytes() == b"x"


def test_pages_read_on_the_gpu_are_valid_on_the_cpu(monkeypatch: Any) -> None:
    from app.core.settings import Settings

    a = settings_hash(Settings(), ("ocr",))
    monkeypatch.setenv("OCR_DEVICE", "cuda")
    monkeypatch.setenv("OCR_DTYPE", "bfloat16")
    assert settings_hash(Settings(), ("ocr",)) == a
    monkeypatch.setenv("OCR_RENDER_DPI", "200")
    assert settings_hash(Settings(), ("ocr",)) != a


def test_interrupted_uploads_go_back_in_the_queue_once(
    db_settings: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    from types import SimpleNamespace

    import rq

    from app.workers import jobs

    a = _register(db_settings, _file(tmp_path, "a.pdf", "one"), "a").version_id
    b = _register(db_settings, _file(tmp_path, "b.pdf", "other"), "b").version_id
    done = _register(db_settings, _file(tmp_path, "c.pdf", "third"), "c").version_id
    _pipeline(db_settings, _stages()).run(done)
    sent: list[Any] = []
    monkeypatch.setattr(
        jobs, "ingest_queue", lambda s=None: SimpleNamespace(job_ids=[f"ingest-{b}"])
    )
    monkeypatch.setattr(jobs, "enqueue_version", lambda i, settings=None: sent.append(i))
    monkeypatch.setattr(rq.Worker, "all", staticmethod(lambda queue=None: []))
    assert jobs.requeue_unfinished(db_settings) == [str(a)] and sent == [a]
    monkeypatch.setattr(rq.Worker, "all", staticmethod(lambda queue=None: ["alive"]))
    assert jobs.requeue_unfinished(db_settings) == []
