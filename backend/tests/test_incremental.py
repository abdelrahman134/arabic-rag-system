"""Incremental ingestion: only stages whose code, settings or input changed re-run."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import select

from app.db.models import DocumentVersion, IngestJob, VersionStatus
from app.db.session import session_scope
from app.ingestion import fingerprint
from app.ingestion.fingerprint import STAGE_ORDER, first_stale, stage_fingerprints
from app.ingestion.model_cache import CachedOCR
from app.ingestion.ocr import OCRResult
from tests.test_ingestion_foundation import _file, _pipeline, _register, _stages

APP = Path(__file__).resolve().parents[1] / "app"


def test_fingerprints_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.settings import Settings

    s = Settings()
    names = list(STAGE_ORDER)
    a = stage_fingerprints(names, "f" * 64, s)
    assert stage_fingerprints(names, "f" * 64, s) == a  # deterministic
    assert first_stale(names, a, stage_fingerprints(names, "e" * 64, s)) == 0  # new input
    real = fingerprint.code_version
    monkeypatch.setattr(
        fingerprint,
        "code_version",
        lambda st, se: real(st, se) + ("x" if st == "chunk" else ""),
    )
    b = stage_fingerprints(names, "f" * 64, s)
    assert first_stale(names, a, b) == names.index("chunk")
    assert all(a[n] == b[n] for n in names[: names.index("chunk")])
    assert all(a[n] != b[n] for n in names[names.index("chunk") :])  # chained


def test_settings_change_invalidates_only_dependent_stages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.settings import Settings

    names = list(STAGE_ORDER)
    a = stage_fingerprints(names, "f" * 64, Settings())
    monkeypatch.setenv("CHUNK_TARGET_TOKENS", "333")
    b = stage_fingerprints(names, "f" * 64, Settings())
    assert first_stale(names, a, b) == names.index("chunk")


def test_factory_order_matches_stage_order() -> None:
    from app.ingestion.stages.finalize import FinalizeStage
    from app.ingestion.stages.indexing import ChunkStage, EmbedStage, EnrichStage
    from app.ingestion.stages.parse import ParseStage
    from app.ingestion.stages.quality import QualityStage
    from app.ingestion.stages.render import RenderStage
    from app.ingestion.stages.tables import TablesStage

    classes = [
        ParseStage,
        QualityStage,
        TablesStage,
        ChunkStage,
        EnrichStage,
        EmbedStage,
        RenderStage,
        FinalizeStage,
    ]
    assert tuple(c.name for c in classes) == STAGE_ORDER
    src = (APP / "ingestion" / "factory.py").read_text("utf-8")
    body = src[src.index("def build_stages") :]
    assert re.findall(r"(\w+Stage)\(", body)[: len(classes)] == [c.__name__ for c in classes]


def _runs(stages: list[Any]) -> tuple[int, ...]:
    return tuple(getattr(s, "runs", -1) for s in stages)


def test_rerun_skips_current_stages_and_reruns_changed_ones(
    db_settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _register(db_settings, _file(tmp_path, "inc.txt", "incremental"), "inc")
    stages = _stages()
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.READY
    assert _runs(stages)[:3] == (1, 1, 1)
    # nothing changed: no stage runs
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.READY
    assert _runs(stages)[:3] == (1, 1, 1)
    # "chunk" code changed: parse stays, chunk/embed/finalize re-run, version READY again
    real = fingerprint.code_version
    monkeypatch.setattr(
        fingerprint, "code_version", lambda st, se: real(st, se) + ("v2" if st == "chunk" else "")
    )
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.READY
    assert _runs(stages)[:3] == (1, 2, 2)
    # "embed" changed: rewinds READY -> PARSING -> CHUNKING and re-runs embed + finalize
    monkeypatch.setattr(
        fingerprint,
        "code_version",
        lambda st, se: real(st, se) + {"chunk": "v2", "embed": "v2"}.get(st, ""),
    )
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.READY
    assert _runs(stages)[:3] == (1, 2, 3)
    with session_scope(db_settings) as s:
        job = s.scalar(select(IngestJob).where(IngestJob.version_id == r.version_id))
        v = s.get(DocumentVersion, r.version_id)
        assert job is not None and v is not None and v.is_latest
        assert set(job.stage_fingerprints) == {st.name for st in stages}


class _CountingOCR:
    name = "counting"

    def __init__(self) -> None:
        self.calls = 0

    def read(self, image: Image.Image) -> OCRResult:
        self.calls += 1
        return OCRResult(f"text {image.size}", self.name, 1.0)


def test_ocr_cache_hits_by_pixels(db_settings: Any) -> None:
    inner = _CountingOCR()
    ocr = CachedOCR(inner, db_settings)
    a = Image.new("RGB", (40, 30), "white")
    b = Image.new("RGB", (40, 30), "white")
    b.putpixel((39, 29), (0, 0, 0))  # differs only in the last pixel
    assert ocr.read(a).text == ocr.read(a.copy()).text
    assert inner.calls == 1
    ocr.read(b)
    assert inner.calls == 2
    assert ocr.read(a).meta.get("cached") is True


def test_interrupted_job_with_stale_stages_restarts_cleanly(
    db_settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _register(db_settings, _file(tmp_path, "cut.txt", "interrupted"), "cut")
    stages = _stages()
    stages[2].fail = KeyboardInterrupt()  # worker killed during "embed": status CHUNKING
    with pytest.raises(KeyboardInterrupt):
        _pipeline(db_settings, stages).run(r.version_id)
    stages[2].fail = None
    real = fingerprint.code_version
    monkeypatch.setattr(  # meanwhile the parser changed: restart from parse
        fingerprint, "code_version", lambda st, se: real(st, se) + ("v2" if st == "parse" else "")
    )
    assert _pipeline(db_settings, stages).run(r.version_id) is VersionStatus.READY
    assert _runs(stages)[:3] == (2, 2, 2)
