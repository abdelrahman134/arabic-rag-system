"""Tests for the synthetic corpus generator and its verifier (need LibreOffice)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook
from PIL import Image

from eval.generate_corpus.__main__ import generate
from eval.generate_corpus.facts import ROLE_GENERAL, build_org_data
from eval.generate_corpus.manifest import Manifest
from eval.generate_corpus.verify import docx_units, pdf_pages, tokens_present, verify
from eval.tests.conftest import SEED

pytestmark = pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice missing")
REQUIRED_FORMATS = {
    "docx",
    "doc",
    "rtf",
    "odt",
    "pptx",
    "ppt",
    "xlsx",
    "xls",
    "csv",
    "tsv",
    "pdf",
    "png",
    "jpg",
    "tiff",
    "txt",
    "md",
    "json",
    "xml",
    "html",
    "log",
}


@pytest.fixture(scope="session")
def manifest(corpus: Path) -> Manifest:
    return Manifest.load(corpus / "manifest.json")


def test_size_and_formats(manifest: Manifest) -> None:
    assert len(manifest.files) >= 40
    assert {f.format for f in manifest.files} >= REQUIRED_FORMATS


def test_required_features_present(manifest: Manifest) -> None:
    feats = {x for f in manifest.files for x in f.features}
    for needed in [
        "heading_styles",
        "no_heading_styles",
        "tracked_changes",
        "footnote",
        "text_box",
        "image_only_slide",
        "speaker_notes",
        "chart",
        "merged_cells",
        "multi_row_header",
        "multiple_sheets",
        "two_column",
        "scanned",
        "mixed_text_and_image",
        "password_protected",
        "corrupted",
        "encoding:windows-1256",
        "encoding:utf-16",
        "mixed_language",
        "versioned",
        "restricted",
        "presentation_form_glyphs",
        "unknown_format",
    ]:
        assert needed in feats, needed


def test_verifier_passes(corpus: Path) -> None:
    rep = verify(corpus)
    assert rep.errors == []
    assert rep.checked >= 100


def test_every_fact_is_placed(manifest: Manifest) -> None:
    placed = {p.fact_id for f in manifest.files for p in f.placements}
    assert placed == set(manifest.facts)


def test_versions_have_one_latest(manifest: Manifest) -> None:
    by_key: dict[str, list[bool]] = {}
    for f in manifest.files:
        by_key.setdefault(f.document_key, []).append(f.is_latest)
    assert all(flags.count(True) == 1 for flags in by_key.values())
    assert any(len(flags) == 2 for flags in by_key.values())


def test_restricted_files_hidden_from_general_role(manifest: Manifest) -> None:
    restricted = [f for f in manifest.files if "restricted" in f.features]
    assert len(restricted) >= 2
    assert all(ROLE_GENERAL not in f.allowed_roles for f in restricted)


def test_files_open_in_native_readers(corpus: Path, manifest: Manifest) -> None:
    from docx import Document
    from pptx import Presentation

    for f in manifest.files:
        p = corpus / f.path
        if f.expected_status == "failed":
            continue
        if f.format == "docx":
            Document(str(p))
        elif f.format == "pptx":
            Presentation(str(p))
        elif f.format == "xlsx":
            load_workbook(p)
        elif f.format == "pdf":
            assert pdf_pages(p)
        elif f.format in ("png", "jpg", "tiff"):
            with Image.open(p) as im:
                im.verify()
        elif f.encoding:
            p.read_bytes().decode(f.encoding)


def test_legacy_encodings_are_real_traps(corpus: Path, manifest: Manifest) -> None:
    for f in manifest.files:
        if f.encoding in ("cp1256", "iso8859_6", "utf-16"):
            with pytest.raises(UnicodeDecodeError):
                (corpus / f.path).read_bytes().decode("utf-8")


def test_tracked_changes_final_text(corpus: Path) -> None:
    text = docx_units(corpus / "it/information_security_policy.docx")["__whole__"]
    assert "at least 12 characters" in text
    assert "812" not in text


def test_deterministic_content(corpus: Path, manifest: Manifest, tmp_path: Path) -> None:
    again = tmp_path / "again"
    generate(again, SEED, force=True)
    m2 = Manifest.load(again / "manifest.json")
    assert m2.model_dump() == manifest.model_dump()
    for rel in ["hr/leave_policy_v2.docx", "procurement/procurement_procedure.docx"]:
        assert docx_units(corpus / rel) == docx_units(again / rel)
    for rel in ["text/it_helpdesk_faq.txt", "finance/vendors.csv", "text/backup_service.log"]:
        assert (corpus / rel).read_bytes() == (again / rel).read_bytes()


def test_other_seed_changes_tables() -> None:
    assert build_org_data(1).computed != build_org_data(2).computed


def test_verifier_detects_wrong_ground_truth(corpus: Path, tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    shutil.copytree(corpus, broken)
    m = Manifest.load(broken / "manifest.json")
    report = m.file("pdf/annual_report_2025.pdf")
    rev = next(p for p in report.placements if p.fact_id == "ar25.revenue")
    report.placements[report.placements.index(rev)] = rev.model_copy(
        update={"ref": rev.ref.model_copy(update={"page": 3})}
    )
    pol = m.file("hr/leave_policy_v2.docx")
    ann = next(p for p in pol.placements if p.fact_id == "leave.annual.v2")
    pol.placements[pol.placements.index(ann)] = ann.model_copy(
        update={"evidence": "إجازة سنوية مدتها 45 يوماً"}
    )
    deck = m.file("presentations/strategy_2026.pptx")
    vis = next(p for p in deck.placements if p.fact_id == "strat.vision")
    deck.placements[deck.placements.index(vis)] = vis.model_copy(update={"check": "ocr_only"})
    m.save(broken / "manifest.json")
    errors = verify(broken).errors
    assert len(errors) == 3, errors
    assert any("ar25.revenue" in e for e in errors)
    assert any("leave.annual.v2" in e for e in errors)
    assert any("strat.vision" in e and "IS in the text layer" in e for e in errors)


@pytest.mark.parametrize(
    ("evidence", "text", "expected"),
    [
        ("30 يوماً", "مدتها 30 امويً", True),  # pdfium reverses tanween words
        ("PRC-07", "نموذج -07PRC مع", True),  # pdfium reorders mixed tokens
        ("185 مليون ريال", "184 مليون ريال", False),
        ("١٤ حادثاً", "14 حادثا", True),  # digit + tashkeel normalisation
    ],
)
def test_token_matching(evidence: str, text: str, expected: bool) -> None:
    assert tokens_present(evidence, text) is expected


def test_ground_truth_covers_every_readable_file(corpus: Path, manifest: Manifest) -> None:
    from eval.generate_corpus.truth import load_truth

    truth = load_truth(corpus / "ground_truth.json")
    readable = {f.path for f in manifest.files if f.expected_status != "failed"}
    assert set(truth) == readable
    for f in manifest.files:
        if f.format == "pdf" and f.path in truth:
            pages = {u.ref.page for u in truth[f.path]}
            assert pages == set(range(1, len(pdf_pages(corpus / f.path)) + 1)), f.path
        for u in truth.get(f.path, []):
            assert u.text.strip(), (f.path, u.ref)
    # Every OCR-only placement's evidence must appear in the truth text of its unit.
    for f in manifest.files:
        for p in f.placements:
            if p.check == "ocr_only":
                units = [u for u in truth[f.path] if u.ref == p.ref or u.ref.file == p.ref.file]
                assert any(tokens_present(p.evidence, u.text) for u in units), (f.path, p.fact_id)
