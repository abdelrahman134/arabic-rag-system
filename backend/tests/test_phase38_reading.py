"""Phase 38: the score of the document pack, and reading scanned pages."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.generation.answer_types import SourceRef
from app.generation.checks import _uncertain_note
from app.ingestion.cell_image import clean_cell
from app.ingestion.cell_reading import CellText, odd_points, read_cells
from app.ingestion.digit_shapes import read_number
from app.ingestion.model import Block
from app.ingestion.page_layout import _differ, lift_stamps, read_page
from app.ingestion.parsers.pdf import _straighten, open_pdf, turned_codes, turned_words, whole_words
from app.ingestion.quality import assess, repair_arabic
from app.tables.extract import check_scanned, detect_tables

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from eval.docpack38 import score  # noqa: E402
from eval.docpack38.score import norm  # noqa: E402

PACK = ROOT / "eval/docpack38"
TRUTH = {t["id"]: t for t in json.loads((PACK / "scan_truth.json").read_text())}


def test_the_pack_is_unchanged() -> None:
    for line in (PACK / "FROZEN.sha256").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        assert hashlib.sha256((PACK / name.lstrip("*")).read_bytes()).hexdigest() == digest, name


def _row(blocks: list[dict], uncertain: list[str] | None = None) -> dict:
    return {"blocks": blocks, "uncertain": uncertain or [], "seconds": 1}


def test_a_perfect_reading_scores_full_marks() -> None:
    for t in TRUTH.values():
        blocks = [{"kind": "paragraph", "text": x} for x in t["lines"]]
        if t["cells"]:
            blocks.append({"kind": "table", "rows": t["cells"]})
            c, bad = score.cells(t, _row(blocks))
            assert (c["right"], bad) == (c["cells"], []), t["id"]
        c, bad = score.lines(t, _row(blocks))
        assert c["order"] == 1 and not bad, (t["id"], bad)


def test_wrong_missing_and_warned_numbers_are_told_apart() -> None:
    t = TRUTH["t03"]
    rows = [list(r) for r in t["cells"]]
    rows[1][1], rows[2][1], rows[3][1] = "9.0", "", "13.5"
    c, _ = score.cells(t, _row([{"kind": "table", "rows": rows}], ["13.5"]))
    assert (c["wrong"], c["missing"], c["warned"]) == (1, 1, 1)


def test_columns_read_across_are_not_in_order() -> None:
    t = TRUTH["c01"]
    title, a, b, x, y = t["lines"]
    c, _ = score.lines(t, _row([{"text": z} for z in (title, x, y, a, b)]))
    assert c["order"] == 0
    c, _ = score.lines(t, _row([{"text": " ".join((title, a, x))}]))
    assert c["order"] == 0


def test_a_mirrored_table_is_wrong() -> None:
    t = TRUTH["t10"]
    c, _ = score.cells(t, _row([{"kind": "table", "rows": [r[::-1] for r in t["cells"]]}]))
    assert c["right"] == 0


def test_a_number_under_a_stamp() -> None:
    t = TRUTH["s02"]
    for text, warn, want in (
        ("رقم 40318", [], (1, 0)),
        ("رقم 4018", ["4018"], (0, 1)),
        ("رقم 4018", [], (0, 0)),
    ):
        c, _ = score.lines(t, _row([{"text": text}], warn))
        assert (c["stamp_right"], c["stamp_marked"]) == want


# ------------------------------------------------------------------ cells
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _cell(text: str, size: int = 34) -> Image.Image:
    im = Image.new("RGB", (420, 90), (236, 236, 232))
    if text:
        ImageDraw.Draw(im).text(
            (120, 22), text, fill=(25, 25, 25), font=ImageFont.truetype(FONT, size)
        )
    return im


def _says(*texts: str):  # type: ignore[no-untyped-def]
    left = list(texts)
    return lambda _im: left.pop(0)


def test_an_empty_cell_with_a_speck_stays_empty() -> None:
    im = _cell("")
    ImageDraw.Draw(im).rectangle((200, 40, 202, 42), fill=(30, 30, 30))
    assert clean_cell(im) is None
    assert read_cells([im], _says()) == [CellText("")]


def test_digit_shapes_read_both_scripts() -> None:
    for text, script in [("1,240", "en"), ("30589", "en"), ("٤٥٠٨", "ar"), ("٨٠", "ar")]:
        cell = clean_cell(_cell(text))
        assert cell is not None
        got = read_number(cell.image, script)
        assert got is not None and got.text.replace(",", "") == norm(text).replace(",", "")
    word = clean_cell(_cell("Hull"))
    assert word is not None and read_number(word.image, "en") is None


def test_a_number_two_readers_agree_on_needs_no_slow_model() -> None:
    assert read_cells([_cell("1240")], _says(), _says("1240")) == [CellText("1240")]


def test_a_number_the_readers_do_not_agree_on_is_unclear() -> None:
    got = read_cells([_cell("1240")], _says("1290"), _says("1246"))
    assert got[0].unclear


def test_a_lone_arabic_number_of_the_model_alone_is_unclear() -> None:
    blurred = _cell("٤٥٠٨").filter(ImageFilter.GaussianBlur(5))
    got = read_cells([blurred], _says("٤٥٠٧"))
    assert got[0].unclear  # too pale: not simply an empty cell
    # a clear one is corrected by the shapes, not by the model
    assert read_cells([_cell("٤٥٠٨")], _says("٤٥٠٧")) == [CellText("٤٥٠٨")]


# ------------------------------------------------------------------ whole tables
def _grid(rows: list[list[str]], merged: tuple[int, int, int, int] | None = None) -> Image.Image:
    w, h = 420, 120
    im = Image.new("RGB", (w * len(rows[0]) + 200, 1500), (240, 240, 236))
    d = ImageDraw.Draw(im)
    for y in range(len(rows) + 1):
        d.line((100, 100 + y * h, 100 + w * len(rows[0]), 100 + y * h), fill=(40, 40, 40), width=3)
    for x in range(len(rows[0]) + 1):
        d.line((100 + x * w, 100, 100 + x * w, 100 + h * len(rows)), fill=(40, 40, 40), width=3)
    if merged:
        y0, x0, y1, x1 = merged
        d.rectangle(
            (100 + x0 * w + 3, 100 + y0 * h + 3, 97 + (x1 + 1) * w, 97 + (y1 + 1) * h),
            fill=(240, 240, 236),
        )
    for y, row in enumerate(rows):
        for x, text in enumerate(row):
            if text:
                place = (150 + x * w, 138 + y * h)
                d.text(place, text, fill=(20, 20, 20), font=ImageFont.truetype(FONT, 38))
    return im


def test_an_english_table_keeps_its_column_order_in_an_arabic_installation() -> None:
    rows = [["Berth", "Depth"], ["North", "South"], ["East", "West"]]
    said = [c for r in rows for c in r]
    blocks = read_page(_grid(rows), _says(*said), rtl=True)
    assert [b["rows"] for b in blocks] == [rows]


def test_a_merged_label_stands_in_every_row_it_covers() -> None:
    rows = [["Yard", "Item"], ["North", "Rope"], ["", "Hook"], ["", "Chain"]]
    im = _grid(rows, merged=(1, 0, 3, 0))
    ImageDraw.Draw(im).text(
        (150, 258), "North", fill=(20, 20, 20), font=ImageFont.truetype(FONT, 38)
    )
    blocks = read_page(im, _says("Yard", "Item", "North", "Rope", "Hook", "Chain"))
    assert blocks[0]["rows"] == [
        ["Yard", "Item"],
        ["North", "Rope"],
        ["North", "Hook"],
        ["North", "Chain"],
    ]


def test_an_unclear_cell_is_named_with_its_place() -> None:
    rows = [["Item", "Count"], ["Rope", "1240"], ["Hook", "310"]]
    blocks = read_page(
        _grid(rows), _says("Item", "Count", "Rope", "1290", "Hook"),
        check=_says("Item", "Count", "Rope", "1246", "Hook", "310"),
    )  # fmt: skip
    assert blocks[0]["unclear"] == [[1, 1]] and len(blocks[0]["doubtful"]) == 1


def test_numbers_under_a_stamp_that_differ_are_doubtful() -> None:
    text = "from 8 to 2 at night. Permit number: 662"
    assert _differ(text, "Permit number: 6625") == ["6625", "662"]
    assert _differ(text, "Permit number: 662") == []


def test_a_lonely_decimal_point_may_be_a_speck() -> None:
    assert odd_points(["Litres", "954", "8100", "887.6", "770", "1,240"]) == [3]
    assert odd_points(["0.83", "0.91", "1.2", "9"]) == []  # too few numbers to tell


# ------------------------------------------------------------------ arithmetic
LIST = [["Item", "Qty", "Price", "Amount"]] + [
    [n, str(q), str(p), str(q * p)]
    for n, q, p in [("a", 3, 15), ("b", 7, 21), ("c", 12, 9), ("d", 5, 44), ("e", 8, 13)]
]


def test_quantity_times_price_marks_the_row_that_does_not_fit_and_changes_nothing() -> None:
    rows = [r[:] for r in LIST]
    rows[2][3] = "141"  # 7 x 21 = 147
    block = {"kind": "table", "rows": rows, "ocr": True}
    good, bad, rules = check_scanned(block, detect_tables(rows)[0][0])
    assert any("Qty x Price" in r for r in rules)
    assert block["unclear"] == [[2, 1], [2, 2], [2, 3]] and "141" in bad and "45" in good
    assert rows[2][3] == "141"


def test_arithmetic_that_fits_confirms_an_unclear_number() -> None:
    block = {"kind": "table", "rows": LIST, "ocr": True, "unclear": [[3, 3]]}
    good, bad, _ = check_scanned(block, detect_tables(LIST)[0][0])
    assert "unclear" not in block and "108" in good and not bad


# ------------------------------------------------------------------ stored text
def test_a_code_in_the_wrong_order_is_turned_only_where_the_page_shows_it() -> None:
    pages = turned_codes(PACK / "files" / "دليل تشغيل الساحة والمستودعات.pdf")
    assert pages[12]["-026YT"] == "YT-026" and not pages[1]
    blocks = [
        Block(kind="table", rows=[["-026YT", "-20C"]]),
        Block(kind="paragraph", text="-026YT"),
    ]
    _straighten(blocks, pages[12], {})
    assert blocks[0].rows == [["YT-026", "-20C"]] and blocks[1].text == "YT-026"


def test_yellow_paper_and_stains_are_no_stamps() -> None:
    page = Image.new("RGB", (1600, 2200), (225, 200, 140))
    draw = ImageDraw.Draw(page)
    for y in range(200, 2000, 60):
        draw.rectangle((200, y, 1400, y + 14), fill=(30, 28, 25))
    assert lift_stamps(page) == (page, [])
    page = Image.new("RGB", (1600, 2200), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle((200, 300, 1400, 314), fill=(20, 20, 20))
    draw.ellipse((600, 280, 660, 340), outline=(200, 120, 60), width=8)
    assert lift_stamps(page)[1] == []
    draw.ellipse((800, 180, 1080, 440), outline=(40, 60, 200), width=8)
    assert len(lift_stamps(page)[1]) == 1


def test_words_in_pieces_are_taken_whole_from_the_pdf_library() -> None:
    assert whole_words("ن وع ا ل ح ادث", "نوع الحادث") == "نوع الحادث"
    assert whole_words("- 025 FL", "-025FL") == "-025FL"
    assert whole_words("ن وع ا ل ح ادث", "الربع الأول") == "ن وع ا ل ح ادث"  # another place
    assert whole_words("المبلغ 1240", "المبلغ 1240") == "المبلغ 1240"


def test_an_article_cut_off_its_word_is_joined() -> None:
    assert repair_arabic("فصل ا لكهرباء")[0] == "فصل الكهرباء"
    assert repair_arabic("فصل ا لكهرباء", pdf=False)[0] == "فصل ا لكهرباء"


def test_a_text_layer_of_loose_letters_is_not_accepted() -> None:
    page = open_pdf(PACK / "files" / "تعليمات الطوارئ في الميناء.pdf")[0]
    assert not assess(page.get_textpage().get_text_range()).ok
    good = open_pdf(PACK / "files" / "دليل تشغيل الساحة والمستودعات.pdf")[4]
    assert assess(good.get_textpage().get_text_range()).ok


class _Signs:
    """A text page: letters with the same number stand in one sign."""

    def __init__(self, text: str, places: list[int]) -> None:
        self.raw, self.text, self.places = self, text, places

    def count_chars(self) -> int:
        return len(self.text)

    def get_charbox(self, i: int) -> tuple[int, int, int, int]:
        x = -10 * self.places[i]  # place 1 is the first one from the right
        return x, 0, x + 9, 10


def test_a_joined_letter_is_turned_by_its_place_not_by_the_word(monkeypatch: Any) -> None:
    import app.ingestion.parsers.pdf as pdf

    fake = SimpleNamespace(FPDFText_GetUnicode=lambda raw, i: ord(raw.text[i]))
    monkeypatch.setattr(pdf, "pdfium_c", fake)
    one_sign = _Signs("خالل خالد", [1, 2, 2, 3, 4, 5, 6, 7, 8])
    assert turned_words(one_sign) == {"خالل": "خلال"}
    assert turned_words(_Signs("خالد", [1, 2, 3, 4])) == {}


def test_a_beginning_from_left_to_right_is_turned(monkeypatch: Any) -> None:
    """A real law holds every word with tanween like this."""
    import app.ingestion.parsers.pdf as pdf

    fake = SimpleNamespace(FPDFText_GetUnicode=lambda raw, i: ord(raw.text[i]))
    monkeypatch.setattr(pdf, "pdfium_c", fake)
    assert turned_words(_Signs("قفو\u064bا", [3, 2, 1, 4, 5])) == {"قفو\u064bا": "وفق\u064bا"}
    assert turned_words(_Signs("وفق\u064bا", [1, 2, 3, 4, 5])) == {}
    assert turned_words(_Signs("2025", [4, 3, 2, 1])) == {}  # numbers do go from left to right
    assert turned_words(_Signs("AB", [2, 1])) == {}


# ------------------------------------------------------------------ answers
def test_an_answer_calculated_from_an_unclear_cell_says_so() -> None:
    src = SourceRef(1, "sql", "list.pdf", "v", "d", page=4, text="Result: total = 1550")
    src.uncertain, src.calculated_from = ["1,240"], ["1240", "310"]
    note = _uncertain_note("The total is 1550 [1].", "en", [src])
    assert "1240" in note and "310" not in note and "page 4" in note
    src.uncertain = []
    assert _uncertain_note("The total is 1550 [1].", "en", [src]) == "The total is 1550 [1]."
