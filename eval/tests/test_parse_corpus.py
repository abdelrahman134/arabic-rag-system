"""Production parsers on the synthetic corpus: expected failures fail with clear reasons,
and every fact placed in a text layer is extracted into the right unit."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.settings import Settings
from eval.parse_check import check_corpus

MODELS = Path(__file__).resolve().parents[2] / "models" / "docling"


@pytest.fixture(scope="session")
def parse_result(corpus: Path):  # type: ignore[no-untyped-def]
    if not MODELS.exists():
        pytest.skip("docling models missing (run `make models`)")
    settings = Settings(parsing={"docling_artifacts_path": MODELS})  # type: ignore[arg-type]
    return check_corpus(corpus, settings)


def test_expected_failures_only(parse_result) -> None:  # type: ignore[no-untyped-def]
    assert parse_result.status_errors == []
    reasons = parse_result.failed
    assert "password-protected" in reasons["pdf/board_resolution_protected.pdf"]
    assert "corrupted" in reasons["pdf/corrupted_report.pdf"]
    assert "unsupported format" in reasons["misc/firmware_dump.bin"]


def test_every_text_fact_extracted(parse_result) -> None:  # type: ignore[no-untyped-def]
    assert parse_result.checked >= 100
    assert parse_result.misses == []


def test_traps(parse_result) -> None:  # type: ignore[no-untyped-def]
    html = "\n".join(u.markdown() for u in parse_result.parsed["text/intranet_news.html"].units)
    assert "اللياقة" not in html  # text that exists only inside <script>/<style>
    itsec = "\n".join(
        u.plain_text() for u in parse_result.parsed["it/information_security_policy.docx"].units
    )
    assert "at least 12 characters" in itsec and "812" not in itsec  # tracked change accepted
    deck = parse_result.parsed["presentations/strategy_2026.pptx"]
    assert not deck.units[4].has_text_layer  # image-only slide flagged for OCR
    assert any(b.kind == "notes" for b in deck.units[3].blocks)
