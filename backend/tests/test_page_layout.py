"""Finding F: OCR resolution, columns, tables and skew."""

from __future__ import annotations

import io
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from app.core.settings import Settings
from app.ingestion.page_layout import analyse, deskew, ink, read_page, strips
from app.ingestion.quality import unconfirmed_numbers


def page(*boxes: tuple[int, int, int, int], size: tuple[int, int] = (1240, 1754)) -> Image.Image:
    """White page with "text lines" (short dark dashes) filling each box."""
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    for x0, y0, x1, y1 in boxes:
        for y in range(y0, y1 - 16, 34):
            for x in range(x0, x1 - 22, 30):
                d.rectangle((x, y, x + 22, y + 14), fill="black")
    return im


def grid(cols: int = 3, rows: int = 4, only: int | None = None) -> Image.Image:
    im = page((150, 100, 1090, 260))
    d = ImageDraw.Draw(im)
    for r in range(rows):
        for c in range(cols):
            box = (150 + c * 300, 400 + r * 70, 450 + c * 300, 470 + r * 70)
            d.rectangle(box, outline="black", width=3)
            if only is None or c == only:
                d.rectangle((box[0] + 100, box[1] + 25, box[0] + 180, box[1] + 45), fill="black")
    return im


def test_columns_are_read_right_to_left_on_arabic_pages() -> None:
    im = page((120, 100, 1120, 180), (120, 260, 560, 900), (680, 260, 1120, 900))
    centre = [((r.box[0] + r.box[2]) // 2) for r in analyse(im)]
    assert len(centre) >= 2 and centre[-2] > 620 > centre[-1]
    centre = [((r.box[0] + r.box[2]) // 2) for r in analyse(im, rtl=False)]
    assert centre[-2] < 620 < centre[-1]


def test_one_column_stays_whole() -> None:
    assert len(analyse(page((120, 100, 1120, 900)))) == 1


def test_ruled_table_becomes_rows_and_cells() -> None:
    blocks = read_page(grid(), lambda _: "س")
    table = next(b for b in blocks if b["kind"] == "table")
    assert [len(r) for r in table["rows"]] == [3, 3, 3, 3]
    assert blocks[0]["kind"] == "paragraph"


def test_first_table_column_is_the_right_one_in_arabic() -> None:
    im = grid(only=2)
    rtl = next(b for b in read_page(im, lambda _: "س") if b["kind"] == "table")["rows"]
    ltr = next(b for b in read_page(im, lambda _: "x", rtl=False) if b["kind"] == "table")["rows"]
    assert rtl[0] == ["س", "", ""] and ltr[0] == ["", "", "x"]


@pytest.mark.parametrize("angle", [-3.0, -1.0, 1.5, 4.0])
def test_skew_is_measured_and_removed(angle: float) -> None:
    im = page((120, 100, 1120, 1200)).rotate(angle, fillcolor="white")
    _, used = deskew(im)
    assert abs(used + angle) <= 0.3


def test_level_page_is_not_touched() -> None:
    im = page((120, 100, 1120, 1200))
    out, used = deskew(im)
    assert used == 0.0 and out is im


def test_dense_page_is_cut_between_lines_not_shrunk() -> None:
    im = page((100, 100, 2300, 3300), size=(2480, 3508))
    parts = strips(im, (100, 100, 2300, 3300), 2_400_000)
    assert len(parts) >= 3
    assert parts[0][1] == 100 and parts[-1][3] == 3300
    marks = ink(im)
    for a, b in pairwise(parts):
        assert a[3] == b[1] and not marks[a[3], 100:2300].any()
        assert (a[2] - a[0]) * (a[3] - a[1]) <= 2_400_000


def test_one_block_is_read_in_one_piece_without_the_margins() -> None:
    """Strips read worse (Nuqta, 55 real pages); noisy margins ruin dirty scans (Tesseract)."""
    im = page((100, 100, 2300, 3300), size=(2480, 3508))
    seen: list[tuple[int, int]] = []
    blocks = read_page(im, lambda x: seen.append(x.size) or "نص")  # type: ignore[func-returns-value]
    assert len(seen) == 1 and [b["kind"] for b in blocks] == ["paragraph"]
    assert 2150 <= seen[0][0] <= 2300 and 3150 <= seen[0][1] <= 3300


def test_blank_page_has_no_regions() -> None:
    assert read_page(Image.new("RGB", (1240, 1754), "white"), lambda _: "noise") == []


def test_unconfirmed_numbers() -> None:
    text = "العقد ١٢٣٤ بتاريخ 12/11/2026 وقيمته 1,250 ريال و7 بنود"
    assert unconfirmed_numbers(text, "1234 on 12/11/2026 for 1250") == []
    assert unconfirmed_numbers(text, "1284 on 12/11/2026 for 1250") == ["1234"]


@pytest.mark.skipif(
    not Path(Settings().parsing.docling_artifacts_path).exists(), reason="layout models missing"
)
def test_scanned_pdf_is_read_at_the_ocr_resolution(db_settings: Any, tmp_path: Path) -> None:
    """OCR_RENDER_DPI=300 existed but was never used: pages came in at 200 dpi."""
    from tests.test_quality import CLEAN_AR, StubOCR

    widths: list[int] = []

    class Recorder(StubOCR):
        def read(self, image: Image.Image) -> Any:
            widths.append(image.width)
            return super().read(image)

    import tests.test_quality as tq

    buf = io.BytesIO()
    page((300, 300, 2200, 2500), size=(2480, 3508)).save(buf, "PDF", resolution=300)
    original, tq.StubOCR = tq.StubOCR, Recorder  # type: ignore[misc]
    try:
        units, _ = tq._run(db_settings, tmp_path, "scan.pdf", buf.getvalue(), CLEAN_AR)
    finally:
        tq.StubOCR = original  # type: ignore[misc]
    assert units[0][0] == "ocr" and max(widths) > 1800  # 1900 px block at 300 dpi, 1267 at 200


def test_scanned_table_is_a_typed_table_with_numbers() -> None:
    """Rows read from a ruled table go through the same typing as native tables (DuckDB)."""
    from app.tables.extract import detect_tables

    words = [
        ["م", "البند", "الكمية", "القيمة"],
        ["1", "مضخة", "12", "1,250.50"],
        ["2", "صمام", "40", "310.00"],
        ["3", "كابل", "7", "95.25"],
    ]
    im = Image.new("RGB", (1240, 900), "white")
    d = ImageDraw.Draw(im)
    xs, ys = [100, 360, 620, 880, 1140], [100, 200, 300, 400, 500]
    for x in xs:
        d.line([(x, ys[0]), (x, ys[-1])], fill="black", width=4)
    for y in ys:
        d.line([(xs[0], y), (xs[-1], y)], fill="black", width=4)
    for y0, y1 in pairwise(ys):
        for x0, x1 in pairwise(xs):
            d.rectangle([x0 + 80, y0 + 35, x1 - 80, y1 - 35], fill="black")
    # The engine sees the cells row by row, left to right on the page.
    seen = iter([c for row in words for c in reversed(row)])
    (block,) = read_page(im, lambda _c: next(seen))
    assert block["kind"] == "table"
    ((table,), _) = detect_tables(block["rows"])
    assert table.columns[:4] == words[0]
    assert table.types[:4] == ["BIGINT", "VARCHAR", "BIGINT", "DOUBLE"]
    assert len(table.rows) == 3 and table.rows[0][3] == 1250.5


def test_large_text_is_reduced_for_tesseract_and_a_stamp_is_left_alone() -> None:
    from app.ingestion.ocr import TesseractEngine

    im = Image.new("RGB", (1000, 700), "white")
    d = ImageDraw.Draw(im)
    for y in range(60, 640, 120):
        for x in range(80, 900, 60):
            d.rectangle([x, y, x + 40, y + 56], fill="black")
    small = TesseractEngine()._fit(im)
    assert small.width == round(1000 * 28 / 57)
    blank = Image.new("RGB", (400, 400), "white")
    assert TesseractEngine()._fit(blank) is blank


def test_a_total_that_does_not_add_up_marks_the_column() -> None:
    from app.tables.extract import detect_tables, total_mismatches

    def table(total: str) -> Any:
        rows = [["Item", "Amount", "Share %"], ["a", "100", "10"], ["b", "250", "90"]]
        ((t,), _) = detect_tables([*rows, ["Total", total, "55"]])
        return t

    assert total_mismatches(table("350")) == {}
    assert total_mismatches(table("380")) == {"Amount": ["100", "250", "380"]}


def test_the_answer_names_an_unconfirmed_number() -> None:
    from app.generation.answer_state import strip_notes
    from app.generation.answer_types import SourceRef
    from app.generation.checks import _uncertain_note

    src = SourceRef(1, "section", "scan.pdf", "v", "d", page=4, text="Paid 1,250 on 12/11/2026")
    src.uncertain = ["1,250"]
    out = _uncertain_note("The amount is 1,250 [1].", "en", [src])
    assert "uncertain values" in out and "1,250" in out and "page 4" in out
    assert strip_notes(out) == "The amount is 1,250 [1]."
    assert _uncertain_note("It was paid on 12/11/2026 [1].", "en", [src]).count("Note") == 0


def test_numbers_in_a_picture_are_checked_by_the_second_engine(tmp_path: Any) -> None:
    from collections import Counter
    from types import SimpleNamespace

    from app.ingestion.ocr import OCRResult
    from app.ingestion.stages.quality import QualityStage

    Image.new("RGB", (200, 80), "white").save(tmp_path / "p.png")

    def engine(name: str, text: str) -> Any:
        return SimpleNamespace(name=name, read=lambda im: OCRResult(text, name, 0.0))

    stage = QualityStage(
        lambda: engine("a", "Total 1,250 on 12/11/2026"), lambda: None,
        engine("b", "Total 1,750 on 12/11/2026"),
    )  # fmt: skip
    stage._record = lambda *a, **k: None  # type: ignore[method-assign]
    ctx = SimpleNamespace(
        settings=SimpleNamespace(ocr=SimpleNamespace(layout=False, max_pixels=10**6)),
        storage=SimpleNamespace(local_path=lambda key: tmp_path / key), stats=Counter(),
    )  # fmt: skip
    flags: dict[str, Any] = {}
    stage._image_regions(ctx, SimpleNamespace(image_key=None),  # type: ignore[arg-type]
                         [{"kind": "image", "image_key": "p.png"}], "en", flags)  # fmt: skip
    assert flags["uncertain_numbers"] == ["1,250"]
