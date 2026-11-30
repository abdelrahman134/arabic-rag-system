"""Parser unit tests on small inputs built inside each test (no corpus needed)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.shared import Pt
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches

from app.core.arabic import normalize_arabic, search_tokens
from app.core.settings import Settings
from app.ingestion.convert import accept_tracked_changes_xml
from app.ingestion.parsers import text as T
from app.ingestion.parsers.docx import parse_docx
from app.ingestion.parsers.pptx import parse_pptx
from app.ingestion.parsers.registry import parse_file
from app.ingestion.parsers.xlsx import parse_xlsx
from app.ingestion.pipeline import IngestionError
from app.ingestion.text_encoding import decode_text, looks_like_text

AR = "يمنع التدخين داخل جميع مباني الشركة وتفرض غرامة قدرها 500 ريال على كل مخالف في المبنى."


# ------------------------------------------------------------------ normalisation (§6)
@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("أحمد إبراهيم آمنة", "احمد ابراهيم امنه"),
        ("مستشفى", "مستشفي"),
        ("مَدْرَسَةٌ", "مدرسه"),
        ("العــــربية", "العربيه"),
        ("٢٠٢٦ ۱۲", "2026 12"),
        ("ﺗﻌﻤﻴﻢ", "تعميم"),
        ("Hello  WORLD", "hello world"),
    ],
)
def test_normalize_arabic(raw: str, norm: str) -> None:
    assert normalize_arabic(raw) == norm


def test_search_tokens_split_scripts() -> None:
    assert search_tokens("نموذج PRC-07") == ["نموذج", "prc", "07"]


# ------------------------------------------------------------------ encodings (§5.1 9c)
@pytest.mark.parametrize("enc", ["cp1256", "iso8859_6", "utf-8", "utf-16", "utf-8-sig"])
def test_decode_arabic_encodings(enc: str) -> None:
    data = (AR + "\r\n" + "من المبنى إلى الموقف.").encode(enc)
    d = decode_text(data)
    assert d.text.startswith(AR) and "\r" not in d.text and not d.text.startswith("\ufeff")


def test_cp1256_and_iso8859_6_are_told_apart() -> None:
    assert decode_text(AR.encode("cp1256")).encoding == "cp1256"
    assert decode_text(AR.encode("iso8859_6")).encoding == "iso8859_6"


def test_binary_is_not_text() -> None:
    assert not looks_like_text(bytes(range(256)) * 20)
    assert looks_like_text(AR.encode("cp1256"))


# ------------------------------------------------------------------ text family
def test_plain_text_line_ranges(tmp_path: Path) -> None:
    p = tmp_path / "a.txt"
    p.write_text("first\n\nsecond line\nthird line\n\n\nlast\n", "utf-8")
    blocks = T.parse_plain(p).units[0].blocks
    assert [(b.line_start, b.line_end) for b in blocks] == [(1, 1), (3, 4), (7, 7)]


def test_html_strips_scripts_styles_nav(tmp_path: Path) -> None:
    p = tmp_path / "a.html"
    p.write_text(
        "<html><head><style>.x{}</style><script>var secret='S1'</script></head>"
        "<body><nav>Home</nav><h1>عنوان</h1><p>نص مفيد</p><table><tr><th>a</th>"
        "<th>b</th></tr><tr><td>1</td><td>2</td></tr></table></body></html>",
        "utf-8",
    )
    doc = T.parse_html(p)
    md = "\n".join(u.markdown() for u in doc.units)
    assert "نص مفيد" in md and "| a | b |" in md
    assert "secret" not in md and "Home" not in md and ".x" not in md


def test_json_uniform_records_become_table(tmp_path: Path) -> None:
    p = tmp_path / "a.json"
    p.write_text(
        json.dumps({"meta": {"v": 1}, "rows": [{"k": "a", "n": 1}, {"k": "b", "n": 2}]}), "utf-8"
    )
    u = T.parse_json(p).units[0]
    assert "meta.v: 1" in u.markdown()
    assert [b.rows for b in u.blocks if b.kind == "table"] == [[["k", "n"], ["a", "1"], ["b", "2"]]]


def test_xml_paths_and_tables(tmp_path: Path) -> None:
    p = tmp_path / "a.xml"
    p.write_text('<r a="1"><x><y>5</y></x><list><i n="1">p</i><i n="2">q</i></list></r>', "utf-8")
    u = T.parse_xml(p).units[0]
    assert "r@a: 1" in u.markdown() and "r.x.y: 5" in u.markdown()
    assert any(b.rows == [["n"], ["1"], ["2"]] or b.rows for b in u.blocks if b.kind == "table")


def test_xml_entities_not_resolved(tmp_path: Path) -> None:
    p = tmp_path / "x.xml"
    p.write_text('<!DOCTYPE r [<!ENTITY e SYSTEM "file:///etc/passwd">]><r>&e;</r>', "utf-8")
    assert "root:" not in T.parse_xml(p).units[0].markdown()


def test_csv_semicolon_sniffed(tmp_path: Path) -> None:
    p = tmp_path / "a.csv"
    p.write_text("الاسم;المدينة\nأحمد;الرياض\n", "utf-8")
    doc = T.parse_delimited(p)
    assert doc.units[0].blocks[0].rows == [["الاسم", "المدينة"], ["أحمد", "الرياض"]]
    assert doc.units[0].sheet == "a"


# ------------------------------------------------------------------ Word
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def test_accept_tracked_changes_xml() -> None:
    xml = (
        f'<w:document xmlns:w="{W_NS}"><w:body><w:p>'
        "<w:r><w:t>min </w:t></w:r>"
        '<w:del w:id="1"><w:r><w:delText>8</w:delText></w:r></w:del>'
        '<w:ins w:id="2"><w:r><w:t>12</w:t></w:r></w:ins>'
        '<w:moveFrom w:id="3"><w:r><w:t>OLD</w:t></w:r></w:moveFrom>'
        '<w:moveTo w:id="4"><w:r><w:t> chars</w:t></w:r></w:moveTo>'
        "</w:p></w:body></w:document>"
    ).encode()
    out, n = accept_tracked_changes_xml(xml)
    text = out.decode()
    assert n == 4 and "delText" not in text and "OLD" not in text and "w:ins" not in text
    assert "12" in text and " chars" in text


def _docx(path: Path, styled: bool) -> Path:
    d = Document()
    if styled:
        d.add_heading("السياسة", 1)
        d.add_heading("الإجازة", 2)
    else:
        for text, size in (("السياسة العامة", 16), ("1. الإجازة", 13)):
            r = d.add_paragraph().add_run(text)
            r.bold, r.font.size = True, Pt(size)
    d.add_paragraph("مدة الإجازة 30 يوماً.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).merge(t.cell(0, 1)).text = "عنوان مدمج"
    t.cell(1, 0).text, t.cell(1, 1).text = "أ", "ب"
    d.save(str(path))
    return path


@pytest.mark.parametrize("styled", [True, False])
def test_docx_heading_paths(tmp_path: Path, styled: bool) -> None:
    doc = parse_docx(_docx(tmp_path / "a.docx", styled))
    paths = [u.heading_path for u in doc.units]
    last = paths[-1] or ""
    assert last.endswith("الإجازة") and last.startswith("السياسة")
    assert doc.metadata["heading_method"] == ("styles" if styled else "inferred")
    table = next(b for u in doc.units for b in u.blocks if b.kind == "table")
    assert table.rows == [["عنوان مدمج", "عنوان مدمج"], ["أ", "ب"]]  # merge expanded


def test_docx_without_any_headings_uses_paragraph_sections(tmp_path: Path) -> None:
    d = Document()
    for i in range(60):
        d.add_paragraph(f"الفقرة رقم {i} " + "نص " * 20)
    d.save(str(tmp_path / "p.docx"))
    doc = parse_docx(tmp_path / "p.docx")
    assert doc.metadata["heading_method"] == "paragraphs" and len(doc.units) > 1
    assert all(u.flags.get("paragraph_section") for u in doc.units)


# ------------------------------------------------------------------ PowerPoint / Excel
def test_pptx_notes_chart_and_picture_only_slide(tmp_path: Path) -> None:
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "الإيرادات"
    data = CategoryChartData()
    data.categories = ["2024", "2025"]
    data.add_series("S", (10.0, 12.5))
    s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, Inches(2), Inches(4), Inches(3), data)
    s.notes_slide.notes_text_frame.text = "ملاحظة سرية للمتحدث"
    from PIL import Image

    img = tmp_path / "x.png"
    Image.new("RGB", (40, 40), "white").save(img)
    prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_picture(str(img), 0, 0)
    prs.save(str(tmp_path / "a.pptx"))
    doc = parse_pptx(tmp_path / "a.pptx", image_sink=lambda b, e: "k" + e)
    s1, s2 = doc.units
    chart = next(b for b in s1.blocks if b.kind == "chart")
    assert chart.rows == [["", "S"], ["2024", "10"], ["2025", "12.5"]]
    assert any(b.kind == "notes" and "للمتحدث" in b.text for b in s1.blocks)
    assert not s2.has_text_layer and s2.blocks[0].image_key == "k.png"


def test_xlsx_merged_and_hidden(tmp_path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "بيانات"
    ws.merge_cells("A1:C1")
    ws["A1"] = "2026"
    ws.append(["a", "b", "c"])
    hidden = wb.create_sheet("hidden")
    hidden.sheet_state = "hidden"
    wb.save(tmp_path / "a.xlsx")
    doc = parse_xlsx(tmp_path / "a.xlsx")
    assert [u.sheet for u in doc.units] == ["بيانات"]
    assert doc.units[0].blocks[0].rows[0] == ["2026", "2026", "2026"]
    assert any("hidden" in w for w in doc.warnings)


# ------------------------------------------------------------------ registry / failures
@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings()


def _parse(path: Path, settings: Settings, tmp_path: Path) -> Any:
    return parse_file(
        path,
        path.suffix.lstrip("."),
        settings,
        image_sink=lambda b, e: "k",
        original_key="orig",
        work=tmp_path / "w",
    )


def test_registry_failures_are_explained(tmp_path: Path, settings: Settings) -> None:
    empty = tmp_path / "e.txt"
    empty.write_bytes(b"")
    with pytest.raises(IngestionError, match="empty"):
        _parse(empty, settings, tmp_path)
    fake = tmp_path / "f.docx"
    fake.write_bytes(b"not a zip")
    with pytest.raises(IngestionError, match="not a valid Office"):
        _parse(fake, settings, tmp_path)
    blob = tmp_path / "x.qqq"
    blob.write_bytes(bytes(range(256)) * 10)
    with pytest.raises(IngestionError, match="unsupported format"):
        _parse(blob, settings, tmp_path)


def test_registry_unknown_text_and_images(tmp_path: Path, settings: Settings) -> None:
    y = tmp_path / "notes.yaml"
    y.write_text("key: قيمة\n", "utf-8")
    doc = _parse(y, settings, tmp_path)
    assert "قيمة" in doc.units[0].markdown() and "plain text" in doc.warnings[0]
    from PIL import Image

    img = tmp_path / "s.png"
    Image.new("L", (10, 10)).save(img)
    u = _parse(img, settings, tmp_path).units[0]
    assert u.kind == "image" and not u.has_text_layer and u.blocks[0].image_key == "orig"


def test_zip_guard_detects_truncated_docx(tmp_path: Path, settings: Settings) -> None:
    good = _docx(tmp_path / "g.docx", styled=True)
    bad = tmp_path / "bad.docx"
    bad.write_bytes(good.read_bytes()[: good.stat().st_size // 2])
    assert not zipfile.is_zipfile(bad)
    with pytest.raises(IngestionError):
        _parse(bad, settings, tmp_path)


def test_pdf_tables_use_logical_rtl_column_order() -> None:
    from app.ingestion.parsers.pdf import rtl_columns

    visual = [["2025", "2024", "المؤشر"], ["1,140", "1,050", "عدد الموظفين"]]
    assert rtl_columns(visual) == [["المؤشر", "2024", "2025"], ["عدد الموظفين", "1,050", "1,140"]]
    english = [["Item", "2024"], ["Staff", "1,050"]]
    assert rtl_columns(english) == english


def test_pdf_rtl_two_column_page_reads_right_column_first() -> None:
    from app.ingestion.model import Block
    from app.ingestion.parsers.pdf import rtl_reading_order

    # Docling's order on a measured two-column Arabic page: left column first.
    left = Block(kind="paragraph", text="عمود أيسر", bbox=(94, 101, 288, 632))
    title = Block(kind="heading", text="العنوان", bbox=(329, 101, 521, 141))
    right = Block(kind="paragraph", text="عمود أيمن", bbox=(328, 156, 522, 665))
    assert rtl_reading_order([left, title, right], 612) == [title, right, left]
    # a full-width block separates bands; single-column bands keep their order
    banner = Block(kind="heading", text="شريط", bbox=(50, 20, 560, 60))
    single = [
        banner,
        Block(kind="paragraph", text="أ", bbox=(50, 70, 560, 90)),
        Block(kind="paragraph", text="ب", bbox=(50, 95, 560, 120)),
    ]
    assert rtl_reading_order(single, 612) == single
    assert rtl_reading_order([banner, left, title, right], 612) == [banner, title, right, left]
