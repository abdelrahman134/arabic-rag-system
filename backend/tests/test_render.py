"""Office page rendering and chunk -> page mapping (citations open page images)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.ingestion.stages.render import RenderedPage, RenderStage, map_chunk, pdf_pages

LINES_1 = ["Annual leave policy", "Employees get 30 days of annual leave per year."]
LINES_2 = [
    "Requests must be submitted 14 days before the leave starts.",
    "يجب تقديم طلب الإجازة قبل أربعة عشر يوماً من بدايتها.",
]


def _page(n: int, lines: list[str]) -> RenderedPage:
    return RenderedPage(
        n,
        600,
        800,
        [{"text": t, "bbox": [0, i * 20, 500, i * 20 + 15]} for i, t in enumerate(lines)],
    )


def test_map_chunk_picks_the_page_and_lines() -> None:
    pages = [_page(1, LINES_1), _page(2, LINES_2)]
    assert map_chunk("Requests must be submitted 14 days before the leave starts.", pages) == (
        2,
        [0],
    )
    ar = "يجب تقديم طلب الإجازة قبل أربعة عشر يوماً من بدايتها"
    assert map_chunk(ar, pages) == (2, [1])


def test_map_chunk_tolerates_reversed_rtl_words() -> None:
    # pdfium sometimes returns Arabic words in visual (reversed) order
    reversed_line = " ".join(w[::-1] for w in LINES_2[1].split())
    pages = [_page(1, LINES_1), _page(2, [LINES_2[0], reversed_line])]
    assert map_chunk(LINES_2[1], pages) == (2, [1])


def test_map_chunk_refuses_when_not_found_or_too_short() -> None:
    pages = [_page(1, LINES_1), _page(2, LINES_2)]
    assert (
        map_chunk("Vehicle fuel cards are renewed every quarter by fleet services.", pages) is None
    )
    assert map_chunk("leave", pages) is None


needs_lo = pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice missing")


@needs_lo
def test_docx_and_pptx_render_and_map(tmp_path: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from pptx import Presentation

    doc = Document()
    for t in LINES_1:
        doc.add_paragraph(t)
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    for t in LINES_2:
        doc.add_paragraph(t)
    docx = tmp_path / "policy.docx"
    doc.save(str(docx))
    pdf = RenderStage._to_pdf(docx, "docx", tmp_path / "w1", "soffice", 180)
    pages = pdf_pages(pdf)
    assert len(pages) == 2
    page, lines = map_chunk(LINES_2[0] + " " + LINES_2[1], pages) or (0, [])
    assert page == 2 and lines
    assert all(0 <= v <= 800 for ln in pages[1].lines for v in ln["bbox"])  # top-left origin

    prs = Presentation()
    for title in (
        "Roadmap 2026 overview of priorities",
        "Data centre migration completes in March 2026",
    ):
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = title
    pptx = tmp_path / "deck.pptx"
    prs.save(str(pptx))
    pages = pdf_pages(RenderStage._to_pdf(pptx, "pptx", tmp_path / "w2", "soffice", 180))
    assert len(pages) == 2
    page, lines = map_chunk("Data centre migration completes in March 2026", pages) or (0, [])
    assert page == 2 and lines  # a long title may wrap onto two lines
