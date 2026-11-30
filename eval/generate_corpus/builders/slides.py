"""PowerPoint decks: inconsistent layouts, image-only slides, charts, notes, tables."""

from __future__ import annotations

import tempfile
from datetime import datetime
from io import BytesIO
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.presentation import Presentation as Prs
from pptx.slide import Slide
from pptx.text.text import TextFrame
from pptx.util import Emu, Inches, Pt

from eval.generate_corpus import render
from eval.generate_corpus.context import FAMILY_AR, FAMILY_LATIN, Corpus
from eval.generate_corpus.docx_tools import has_arabic
from eval.generate_corpus.facts import ORG_AR, PUBLIC

LAYOUT_TITLE, LAYOUT_CONTENT, LAYOUT_TITLE_ONLY, LAYOUT_BLANK = 0, 1, 5, 6
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _new() -> Prs:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    cp = prs.core_properties
    cp.author = cp.last_modified_by = "ESES Communications"
    cp.created = cp.modified = datetime(2026, 1, 20, 10, 0, 0)
    return prs


def _fill(tf: TextFrame, lines: list[str], size: int = 24, bold_first: bool = False) -> None:
    """Write lines into a text frame with per-paragraph direction and fonts."""
    tf.clear()
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        run = p.add_run()
        run.text = line
        run.font.size = Pt(size)
        run.font.bold = bold_first and i == 0
        ar = has_arabic(line)
        run.font.name = FAMILY_AR if ar else FAMILY_LATIN
        rpr = run._r.get_or_add_rPr()
        cs = etree.SubElement(rpr, f"{{{_A}}}cs")
        cs.set("typeface", FAMILY_AR)
        if ar:
            ppr = p._p.get_or_add_pPr()
            ppr.set("rtl", "1")
            ppr.set("algn", "r")


def _title_slide(prs: Prs, title: str, subtitle: str) -> Slide:
    s = prs.slides.add_slide(prs.slide_layouts[LAYOUT_TITLE])
    _fill(s.shapes.title.text_frame, [title], 40)
    _fill(s.placeholders[1].text_frame, [subtitle], 24)
    return s


def _bullets(prs: Prs, title: str, lines: list[str]) -> Slide:
    s = prs.slides.add_slide(prs.slide_layouts[LAYOUT_CONTENT])
    _fill(s.shapes.title.text_frame, [title], 34)
    _fill(s.placeholders[1].text_frame, lines, 24)
    return s


def _image_only(prs: Prs, png: bytes) -> Slide:
    s = prs.slides.add_slide(prs.slide_layouts[LAYOUT_BLANK])
    s.shapes.add_picture(BytesIO(png), 0, 0, width=prs.slide_width, height=prs.slide_height)
    return s


def _png(img: object) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG")  # type: ignore[attr-defined]
    return buf.getvalue()


def _table(slide: Slide, rows: list[list[str]], top: float = 1.8) -> None:
    rtl = has_arabic(rows[0][0])
    shape = slide.shapes.add_table(
        len(rows), len(rows[0]), Inches(0.8), Inches(top), Inches(11.7), Inches(0.6 * len(rows))
    )
    tbl = shape.table
    if rtl:
        tbl._tbl.tblPr.set("rtl", "1")
    for r, row in enumerate(rows):
        for col, val in enumerate(row):
            _fill(tbl.cell(r, col).text_frame, [val], 18, bold_first=r == 0)


def build_strategy(c: Corpus) -> None:
    """Arabic strategy deck with every slide 'shape' we want to test."""
    path = "presentations/strategy_2026.pptx"
    e = c.add(
        path,
        title="الخطة الاستراتيجية 2026",
        languages=["ar"],
        features=[
            "inconsistent_layouts",
            "image_only_slide",
            "chart",
            "speaker_notes",
            "table",
            "free_text_boxes",
        ],
        allowed_roles=PUBLIC,
    )
    prs = _new()
    _title_slide(prs, "الخطة الاستراتيجية 2026", ORG_AR)
    _bullets(
        prs,
        "رؤيتنا",
        [
            "أن نكون الشريك الهندسي الأول في المنطقة بحلول عام 2030",
            "تقديم حلول هندسية مستدامة وعالية الجودة",
        ],
    )
    c.place(e, "strat.vision", "الشريك الهندسي الأول في المنطقة بحلول عام 2030", slide=2)

    s = prs.slides.add_slide(prs.slide_layouts[LAYOUT_TITLE_ONLY])
    _fill(s.shapes.title.text_frame, ["مؤشرات الأداء المستهدفة 2026"], 32)
    _table(
        s,
        [
            ["المؤشر", "المستهدف"],
            ["الإيرادات", "210 مليون ريال"],
            ["رضا العملاء", "90%"],
            ["معدل الحوادث المسجلة", "أقل من 10"],
        ],
    )
    c.place(e, "strat.revenue_target", "210 مليون ريال", slide=3, part="table")
    c.place(e, "strat.incident_target", "معدل الحوادث المسجلة أقل من 10", slide=3, part="table")

    s = _bullets(
        prs,
        "خطة القوى العاملة",
        ["التوسع في الكوادر الهندسية الوطنية", "برامج استقطاب لحديثي التخرج"],
    )
    _fill(
        s.notes_slide.notes_text_frame,
        ["ملاحظات المتحدث: نستهدف توظيف 120 مهندساً خلال عام 2026، نصفهم من حديثي التخرج."],
    )
    c.place(e, "strat.hiring", "توظيف 120 مهندساً", slide=4, part="notes")

    img = render.text_image(
        [
            ("هدف الاستدامة", 72, True),
            ("", 40, False),
            ("خفض استهلاك الطاقة بنسبة 15% بحلول نهاية 2026", 54, False),
            ("في جميع مواقع الشركة", 44, False),
        ],
        width=1920,
        height=1080,
        margin=140,
        bg="#eef6ee",
        align="center",
    )
    _image_only(prs, _png(img))
    c.drawn(path, img, slide=5)
    c.place(
        e, "strat.energy", "خفض استهلاك الطاقة بنسبة 15%", slide=5, check="ocr_only", part="image"
    )

    s = prs.slides.add_slide(prs.slide_layouts[LAYOUT_TITLE_ONLY])
    _fill(s.shapes.title.text_frame, ["الإيرادات السنوية (مليون ريال)"], 32)
    data = CategoryChartData()
    data.categories = ["2023", "2024", "2025"]
    data.add_series("الإيرادات", (150, 168, 185))
    s.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1.5), Inches(1.6), Inches(10), Inches(5.4), data
    )
    c.place(e, "strat.revenue_history", "185", slide=6, part="chart")

    s = prs.slides.add_slide(prs.slide_layouts[LAYOUT_BLANK])
    box = s.shapes.add_textbox(Inches(6.5), Inches(4.8), Inches(6.2), Inches(1.4))
    _fill(box.text_frame, ["قيمنا: النزاهة، التميز، السلامة أولاً"], 30)
    box2 = s.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(5), Inches(1))
    _fill(box2.text_frame, ["ESES 2026"], 20)
    c.place(e, "strat.values", "النزاهة، التميز، السلامة أولاً", slide=7, part="text_box")
    prs.save(str(c.path(path)))


def build_it_roadmap(c: Corpus) -> None:
    """English roadmap; one slide is only a picture of a table."""
    path = "presentations/it_roadmap_2026.pptx"
    e = c.add(
        path,
        title="IT Roadmap 2026",
        languages=["en"],
        features=["image_only_slide", "speaker_notes", "table_as_image"],
        allowed_roles=PUBLIC,
    )
    prs = _new()
    _title_slide(prs, "IT Roadmap 2026", "Information Technology Department")
    _bullets(
        prs,
        "ERP Programme",
        [
            "Project Falcon: new ERP go-live on 1 September 2026",
            "Integration partner: Bluepeak Systems",
            "Finance and procurement modules first",
        ],
    )
    c.place(e, "itr.falcon", "go-live on 1 September 2026", slide=2)
    c.place(e, "itr.vendor", "Bluepeak Systems", slide=2)
    img = render.table_image(
        [
            ["Item", "Target"],
            ["Data centre tier", "Tier III"],
            ["Uptime target", "99.95%"],
            ["Backup RPO", "15 minutes"],
        ],
        col_width=620,
        row_height=110,
    )
    _image_only(prs, _png(img))
    c.drawn(path, img, slide=3)
    c.place(e, "itr.uptime", "99.95%", slide=3, check="ocr_only", part="image")
    s = _bullets(prs, "Infrastructure", ["Network refresh in all sites", "Wi-Fi 7 pilot"])
    _fill(
        s.notes_slide.notes_text_frame,
        ["Speaker notes: email will be migrated to the on-prem Exchange cluster in Q4."],
    )
    c.place(e, "itr.cloud_note", "on-prem Exchange cluster in Q4", slide=4, part="notes")
    prs.save(str(c.path(path)))


def build_projects_status(c: Corpus) -> None:
    """Arabic deck with English terms; a status table."""
    path = "presentations/projects_status_q1_2026.pptx"
    e = c.add(
        path,
        title="تقرير حالة المشاريع - الربع الأول 2026",
        languages=["ar", "en"],
        features=["table", "mixed_language"],
        allowed_roles=PUBLIC,
    )
    prs = _new()
    _title_slide(prs, "تقرير حالة المشاريع - الربع الأول 2026", "مكتب إدارة المشاريع (PMO)")
    s = prs.slides.add_slide(prs.slide_layouts[LAYOUT_TITLE_ONLY])
    _fill(s.shapes.title.text_frame, ["ملخص حالة المشاريع"], 32)
    _table(
        s,
        [
            ["رمز المشروع", "اسم المشروع", "نسبة الإنجاز", "الحالة"],
            ["P-101", "تحديث محطة التحلية (Desalination upgrade)", "65%", "حسب الخطة"],
            ["P-102", "تحديث نظام SCADA", "40%", "حسب الخطة"],
            ["P-103", "مسح شبكة الطرق", "90%", "متقدم"],
            ["P-104", "استبدال المضخات الرئيسية", "30%", "متأخر"],
        ],
    )
    c.place(e, "pst.p101", "65%", slide=2, part="table")
    c.place(e, "pst.p104_progress", "استبدال المضخات الرئيسية 30% متأخر", slide=2, part="table")
    _bullets(
        prs,
        "المخاطر والتحديات",
        [
            "المشروع P-104 متأخر بسبب تأخر توريد المعدات من المورد.",
            "خطة معالجة: تفعيل مورد بديل خلال شهر أبريل.",
        ],
    )
    c.place(e, "pst.p104", "تأخر توريد المعدات", slide=3)
    prs.save(str(c.path(path)))


def legacy_sources(c: Corpus, tmp: Path) -> dict[str, Path]:
    """Source .pptx for the legacy .ppt (converted later)."""
    prs = _new()
    _title_slide(prs, "مراجعة الربع الأول 2026", ORG_AR)
    _bullets(
        prs, "أبرز النتائج", ["بلغت إيرادات الربع الأول 48.6 مليون ريال", "نسبة رضا العملاء 87%"]
    )
    src = tmp / "q1_2026_review.pptx"
    prs.save(str(src))
    e = c.add(
        "legacy/q1_2026_review.ppt",
        title="مراجعة الربع الأول 2026",
        languages=["ar"],
        features=["legacy_format"],
        allowed_roles=PUBLIC,
        source_of=src.name,
    )
    c.place(e, "ppt.q1_revenue", "48.6 مليون ريال", slide=2)
    c.place(e, "ppt.csat", "رضا العملاء 87%", slide=2)
    return {"legacy/q1_2026_review.ppt": src}


def build_all(c: Corpus) -> dict[str, Path]:
    """Build every deck; return legacy sources still to be converted."""
    build_strategy(c)
    build_it_roadmap(c)
    build_projects_status(c)
    return legacy_sources(c, Path(tempfile.mkdtemp(prefix="legacy-ppt-")))


__all__ = ["Emu", "build_all"]
