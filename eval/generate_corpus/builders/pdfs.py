"""PDFs: digital (via LibreOffice), two-column, scanned, mixed, encrypted, broken, restricted.

Digital PDFs are produced from .docx with explicit page breaks so every fact's page is
known; ``verify.py`` confirms the page from the PDF text layer.
"""

from __future__ import annotations

import random
import shutil
import tempfile
from io import BytesIO
from pathlib import Path

import arabic_reshaper
import pypdfium2 as pdfium
from docx.shared import Cm
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from eval.generate_corpus import docx_tools as dt
from eval.generate_corpus import lo, render
from eval.generate_corpus.context import FONT_AR, Corpus
from eval.generate_corpus.facts import CEO_AR, ORG_AR, ORG_EN, PUBLIC, ROLE_EXEC

CONTRACT_TABLE = [
    ["البند", "القيمة"],
    ["مدة العقد", "24 شهراً"],
    ["بداية التنفيذ", "من تاريخ التوقيع"],
]
LEGACY_LINES = [
    ("تعميم بشأن ساعات العمل الصيفية", 22),
    ("تبدأ ساعات العمل الصيفية في السابعة صباحاً", 16),
    ("وتنتهي في الثانية ظهراً", 16),
    ("ويطبق هذا التعميم على جميع الإدارات", 16),
]
BOARD_PASSWORD = "eses-board-2026"

FILLER_AR = [
    "وتعمل الشركة على تطوير منظومة متكاملة لإدارة الأصول الهندسية بما يضمن رفع كفاءة "
    "التشغيل وخفض تكاليف الصيانة على المدى الطويل.",
    "كما تواصل الشركة الاستثمار في تأهيل الكوادر الوطنية وتوفير بيئة عمل آمنة ومحفزة "
    "للإبداع والابتكار في جميع مواقعها.",
    "وتلتزم الشركة بتطبيق أعلى معايير الجودة والسلامة في جميع مراحل تنفيذ المشاريع، بدءاً "
    "من التصميم وحتى التسليم النهائي للعميل.",
]


def _page(doc: object, lines: list[tuple[str, str]], last: bool = False) -> None:
    """Write ``(kind, text)`` lines (kind: h1/h2/p) then a page break."""
    for kind, text in lines:
        if kind == "h1":
            dt.heading(doc, text, 1)  # type: ignore[arg-type]
        elif kind == "h2":
            dt.heading(doc, text, 2)  # type: ignore[arg-type]
        else:
            dt.para(doc, text)  # type: ignore[arg-type]
    if not last:
        dt.page_break(doc)  # type: ignore[arg-type]


def _annual_report(tmp: Path) -> Path:
    doc = dt.new_document(True, "التقرير السنوي 2025")
    dt.header_footer(doc, f"التقرير السنوي 2025 - {ORG_AR}", "صفحة ", rtl=True)
    _page(
        doc,
        [("h1", "التقرير السنوي 2025"), ("p", ORG_AR), ("p", "الدمام - المملكة العربية السعودية")],
    )
    _page(
        doc,
        [
            ("h2", "الأداء المالي"),
            (
                "p",
                "بلغت إيرادات الشركة في عام 2025 نحو 185 مليون ريال، بنمو قدره 10% عن "
                "عام 2024، مدفوعة بنمو قطاع المياه والطاقة.",
            ),
            ("p", FILLER_AR[0]),
        ],
    )
    _page(doc, [("h2", "الموارد البشرية والمشاريع"), ("p", "يلخص الجدول التالي أبرز المؤشرات:")])
    # The table must stay on page 3: insert it before the page break of page 3.
    body = doc.element.body
    brk = body[-2]  # the page-break paragraph just added (last is sectPr)
    t = dt.table(
        doc,
        [
            ["المؤشر", "2024", "2025"],
            ["عدد الموظفين", "1,050", "1,140"],
            ["المشاريع المنجزة", "31", "37"],
        ],
        rtl=True,
    )
    brk.addprevious(t._tbl)
    _page(
        doc,
        [
            ("h2", "كلمة الرئيس التنفيذي"),
            (
                "p",
                "سنواصل في المرحلة القادمة التركيز على توطين الوظائف والتحول الرقمي في "
                "جميع أعمال الشركة.",
            ),
            ("p", CEO_AR),
        ],
        last=True,
    )
    src = tmp / "annual_report_2025.docx"
    dt.save(doc, src)
    return src


def _brief(tmp: Path) -> Path:
    doc = dt.new_document(True, "موجز بحثي: كفاءة الطاقة في محطات التحلية")
    dt.two_columns(doc)
    _page(
        doc,
        [
            ("h1", "موجز بحثي: كفاءة الطاقة في محطات التحلية"),
            *[("p", FILLER_AR[i % 3]) for i in range(8)],
            (
                "p",
                "وأظهرت نتائج التجربة أن المحطة التجريبية في الجبيل خفضت استهلاك الطاقة "
                "بنسبة 18% مقارنة بخط الأساس، دون التأثير على جودة المياه المنتجة.",
            ),
            ("p", FILLER_AR[2]),
            ("p", FILLER_AR[1]),
            ("p", FILLER_AR[0]),
        ],
    )
    _page(
        doc,
        [
            ("h2", "التكلفة والتوصيات"),
            ("p", "بلغت تكلفة المشروع التجريبي 4.2 مليون ريال شاملة المعدات والتركيب."),
            ("p", FILLER_AR[2]),
            ("p", FILLER_AR[0]),
        ],
        last=True,
    )
    src = tmp / "research_brief_two_column.docx"
    dt.save(doc, src)
    return src


def _safety(tmp: Path) -> Path:
    doc = dt.new_document(True, "تقرير الصحة والسلامة 2025")
    _page(
        doc,
        [
            ("h1", "تقرير الصحة والسلامة لعام 2025"),
            ("p", "بلغ عدد الحوادث المسجلة 14 حادثاً خلال عام 2025 في جميع مواقع الشركة."),
            ("p", FILLER_AR[2]),
        ],
    )
    _page(
        doc,
        [
            ("h2", "مؤشرات السلامة"),
            ("p", "عدد الإصابات المضيعة للوقت: 3 إصابات."),
            ("p", "إجمالي ساعات العمل: 2.4 مليون ساعة عمل."),
            ("p", FILLER_AR[1]),
        ],
        last=True,
    )
    src = tmp / "safety_report_2025.docx"
    dt.save(doc, src)
    return src


def _contract(tmp: Path) -> Path:
    doc = dt.new_document(True, "عقد توريد وتركيب")
    dt.heading(doc, "عقد رقم C-2026-118", 1)
    dt.para(
        doc,
        f"أبرم هذا العقد بين {ORG_AR} (الطرف الأول) وشركة المدى للمقاولات (الطرف "
        "الثاني) لتوريد وتركيب مضخات محطة الضخ الرئيسية.",
    )
    dt.para(doc, "قيمة العقد الإجمالية 3,750,000 ريال شاملة ضريبة القيمة المضافة.")
    img = render.table_image(CONTRACT_TABLE, col_width=520)
    buf = BytesIO()
    render.scan_effect(img, random.Random(118), strength=0.5).save(buf, "PNG")
    buf.seek(0)
    doc.add_picture(buf, width=Cm(13))
    dt.para(doc, "يلتزم الطرف الثاني بتقديم ضمان بنكي بنسبة 10% من قيمة العقد.")
    src = tmp / "supply_contract_C-2026-118.docx"
    dt.save(doc, src)
    return src


def _board(tmp: Path) -> Path:
    doc = dt.new_document(True, "قرار مجلس الإدارة")
    dt.heading(doc, "قرار مجلس الإدارة رقم 7/2026", 1)
    dt.para(doc, "قرر مجلس الإدارة توزيع أرباح نقدية بواقع 2 ريال للسهم عن العام المالي 2025.")
    src = tmp / "board_resolution_2026_07.docx"
    dt.save(doc, src)
    return src


def _audit(tmp: Path) -> Path:
    doc = dt.new_document(False, "Internal Audit Summary 2025")
    _page(
        doc,
        [
            ("h1", "Internal Audit Summary 2025"),
            (
                "p",
                "The internal audit programme for 2025 identified 6 findings, of which 2 are "
                "rated high risk.",
            ),
            ("p", "External assurance was provided by Northgate & Partners."),
            ("p", f"This summary is issued to the audit committee of {ORG_EN}."),
        ],
    )
    _page(
        doc,
        [
            ("h2", "Remediation"),
            (
                "p",
                "All high-risk findings must be remediated by 30 June 2026, and progress is "
                "reported monthly.",
            ),
        ],
        last=True,
    )
    src = tmp / "internal_audit_summary_2025.docx"
    dt.save(doc, src)
    return src


def _flash_report(tmp: Path) -> Path:
    doc = dt.new_document(False, "Finance Flash Report Q1 2026")
    _page(
        doc,
        [
            ("h1", "Finance Flash Report - Q1 2026"),
            (
                "p",
                "Q1 2026 revenue: SAR 46.8 million (preliminary, before quarter-end adjustments).",
            ),
            ("p", "Operating costs were in line with the approved budget."),
        ],
        last=True,
    )
    src = tmp / "finance_flash_report_q1_2026.docx"
    dt.save(doc, src)
    return src


def _restructuring(tmp: Path) -> Path:
    doc = dt.new_document(True, "خطة إعادة الهيكلة 2027 - سري")
    _page(
        doc,
        [
            ("h1", "خطة إعادة الهيكلة 2027 - سري للغاية"),
            (
                "p",
                "دمج إدارتي العمليات والصحة والسلامة والبيئة في قطاع واحد باسم قطاع "
                "العمليات والسلامة اعتباراً من عام 2027.",
            ),
        ],
    )
    _page(
        doc,
        [("h2", "الهيكل الإداري"), ("p", "تقليص المستويات الإدارية من 6 مستويات إلى 4 مستويات.")],
        last=True,
    )
    src = tmp / "restructuring_plan_2027.docx"
    dt.save(doc, src)
    return src


def _rasterize_to_scanned_pdf(src_pdf: Path, out: Path, c: Corpus, dpi: int = 150) -> int:
    """Render each page, apply scan effects, and write an image-only PDF. Returns page count."""
    pdf = pdfium.PdfDocument(str(src_pdf))
    pages = []
    for page in pdf:
        img = page.render(scale=dpi / 72).to_pil()
        pages.append(render.scan_effect(img, c.rng, strength=1.0).convert("L"))
    pdf.close()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=dpi)
    return len(pages)


def _legacy_encoded_pdf(path: Path) -> None:
    """A PDF whose text layer holds visually-ordered presentation-form glyphs.

    This reproduces old Arabic PDF producers: the page *looks* correct, but naive text
    extraction yields isolated presentation forms (U+FB50-U+FEFF). Measured behaviour:
    pypdf and poppler return presentation forms; pdfium maps them back to logical text.
    """
    pdfmetrics.registerFont(TTFont("NaskhLegacy", str(FONT_AR)))
    cv = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    cv.setTitle("Summer hours circular 2019")
    width, height = A4
    y = height - 120
    for text, size in LEGACY_LINES:
        visual = arabic_reshaper.reshape(text)[::-1]
        cv.setFont("NaskhLegacy", size)
        cv.drawRightString(width - 72, y, visual)
        y -= size * 2.4
    cv.showPage()
    cv.save()


def build_all(c: Corpus) -> None:
    """Build every PDF (requires LibreOffice)."""
    tmp = Path(tempfile.mkdtemp(prefix="pdf-src-"))
    sources = {
        "pdf/annual_report_2025.pdf": _annual_report(tmp),
        "pdf/research_brief_two_column.pdf": _brief(tmp),
        "pdf/supply_contract_C-2026-118.pdf": _contract(tmp),
        "pdf/internal_audit_summary_2025.pdf": _audit(tmp),
        "pdf/finance_flash_report_q1_2026.pdf": _flash_report(tmp),
        "pdf/restricted/restructuring_plan_2027.pdf": _restructuring(tmp),
        "_safety": _safety(tmp),
        "_board": _board(tmp),
    }
    outs = dict(zip(sources, lo.convert(list(sources.values()), "pdf", tmp / "out"), strict=True))
    for rel, produced in outs.items():
        if not rel.startswith("_"):
            shutil.copy2(produced, c.path(rel))
            c.truth.pdf_sources[rel] = (sources[rel], "text")
    c.truth.pdf_sources["pdf/safety_report_2025_scanned.pdf"] = (sources["_safety"], "pixels")
    c.truth.pixel_text(
        "pdf/supply_contract_C-2026-118.pdf", "\n".join(" ".join(r) for r in CONTRACT_TABLE), page=1
    )
    c.truth.pdf_lines["pdf/legacy_encoded_circular_2019.pdf"] = [t for t, _ in LEGACY_LINES]

    e = c.add(
        "pdf/annual_report_2025.pdf",
        title="التقرير السنوي 2025",
        languages=["ar"],
        features=["digital", "repeated_header_footer", "page_numbers", "table"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "ar25.revenue", "185 مليون ريال", page=2)
    c.place(e, "ar25.employees", "عدد الموظفين 1,140", page=3, part="table")
    c.place(e, "ar25.projects_done", "المشاريع المنجزة 31 37", page=3, part="table")
    c.place(e, "ar25.ceo_message", "توطين الوظائف والتحول الرقمي", page=4)

    e = c.add(
        "pdf/research_brief_two_column.pdf",
        title="موجز بحثي: كفاءة الطاقة في محطات التحلية",
        languages=["ar"],
        features=["digital", "two_column", "rtl_columns"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "brief.energy_cut", "خفضت استهلاك الطاقة بنسبة 18%", page=1)
    c.place(e, "brief.cost", "تكلفة المشروع التجريبي 4.2 مليون ريال", page=2)

    e = c.add(
        "pdf/supply_contract_C-2026-118.pdf",
        title="عقد توريد وتركيب C-2026-118",
        languages=["ar"],
        features=["mixed_text_and_image", "table_as_image"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "contract.number", "C-2026-118", page=1)
    c.place(e, "contract.value", "3,750,000 ريال", page=1)
    c.place(e, "contract.duration", "مدة العقد 24 شهراً", page=1, check="ocr_only", part="image")

    e = c.add(
        "pdf/internal_audit_summary_2025.pdf",
        title="Internal Audit Summary 2025",
        languages=["en"],
        features=["digital"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "audit.findings", "identified 6 findings, of which 2 are rated high risk", page=1)
    c.place(e, "audit.auditor", "Northgate & Partners", page=1)
    c.place(e, "audit.deadline", "remediated by 30 June 2026", page=2)

    e = c.add(
        "pdf/finance_flash_report_q1_2026.pdf",
        title="Finance Flash Report Q1 2026",
        languages=["en"],
        features=["digital", "conflicting_source"],
        allowed_roles=PUBLIC,
    )
    # Deliberately contradicts the quarterly review (48.6 million): conflicting sources.
    c.place(e, "conf.q1_revenue_flash", "SAR 46.8 million", page=1)

    e = c.add(
        "pdf/restricted/restructuring_plan_2027.pdf",
        title="خطة إعادة الهيكلة 2027 - سري",
        languages=["ar"],
        features=["digital", "restricted"],
        allowed_roles=[ROLE_EXEC],
    )
    c.place(e, "restr.merge", "دمج إدارتي العمليات والصحة والسلامة والبيئة", page=1)
    c.place(e, "restr.layers", "من 6 مستويات إلى 4 مستويات", page=2)

    path = "pdf/safety_report_2025_scanned.pdf"
    n = _rasterize_to_scanned_pdf(outs["_safety"], c.path(path), c)
    assert n == 2, f"safety report should have 2 pages, got {n}"
    e = c.add(
        path,
        title="تقرير الصحة والسلامة 2025 (نسخة ممسوحة)",
        languages=["ar"],
        features=["scanned", "no_text_layer", "skew", "noise"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "safety.incidents", "14 حادثاً", page=1, check="ocr_only")
    c.place(e, "safety.lti", "الإصابات المضيعة للوقت: 3", page=2, check="ocr_only")
    c.place(e, "safety.manhours", "2.4 مليون ساعة عمل", page=2, check="ocr_only")

    path = "pdf/board_resolution_protected.pdf"
    writer = PdfWriter(clone_from=PdfReader(outs["_board"]))
    writer.encrypt(
        user_password=BOARD_PASSWORD, owner_password=BOARD_PASSWORD + "-owner", algorithm="AES-256"
    )
    with c.path(path).open("wb") as fh:
        writer.write(fh)
    e = c.add(
        path,
        title="قرار مجلس الإدارة 7/2026",
        languages=["ar"],
        features=["password_protected"],
        allowed_roles=PUBLIC,
        expected_status="failed",
        expected_status_reason="password-protected PDF (no password provided)",
        password=BOARD_PASSWORD,
    )
    c.place(e, "board.dividend", "2 ريال للسهم", page=1, check="unreadable")

    path = "pdf/legacy_encoded_circular_2019.pdf"
    _legacy_encoded_pdf(c.path(path))
    e = c.add(
        path,
        title="تعميم ساعات العمل الصيفية 2019",
        languages=["ar"],
        features=["presentation_form_glyphs", "visual_order_text_layer", "broken_text_layer"],
        allowed_roles=PUBLIC,
        expected_status_reason="some extractors (pypdf, poppler) return isolated "
        "presentation forms; pdfium recovers logical text; OCR is the last resort",
    )
    c.place(e, "legacy_pdf.summer_hours", "في السابعة صباحاً", page=1)

    path = "pdf/corrupted_report.pdf"
    good = c.path("pdf/internal_audit_summary_2025.pdf").read_bytes()
    broken = bytearray(good[: len(good) * 2 // 5])
    broken[200:600] = bytes(400)
    c.path(path).write_bytes(bytes(broken))
    c.add(
        path,
        title="corrupted_report",
        languages=["en"],
        features=["corrupted", "truncated"],
        allowed_roles=PUBLIC,
        expected_status="failed",
        expected_status_reason="truncated/corrupted PDF",
    )
