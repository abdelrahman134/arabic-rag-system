"""Standalone images: scanned notices, receipt, org chart diagram, bar chart, whiteboard."""

from __future__ import annotations

from eval.generate_corpus import render
from eval.generate_corpus.context import Corpus
from eval.generate_corpus.facts import CEO_AR, COO_AR, DEPT, PUBLIC


def build_all(c: Corpus) -> None:
    """Build every image file."""
    path = "images/email_maintenance_notice.png"
    img = render.text_image(
        [
            ("إعلان", 70, True),
            ("", 30, False),
            ("سيتم إيقاف خدمة البريد الإلكتروني للصيانة الدورية", 44, False),
            ("يوم الجمعة 20 فبراير 2026", 44, True),
            ("من الساعة 1:00 حتى الساعة 5:00 فجراً", 44, False),
            ("", 30, False),
            ("إدارة تقنية المعلومات", 38, False),
        ],
        width=1654,
        height=1100,
        align="center",
        border=True,
    )
    render.save_image(render.scan_effect(img, c.rng, strength=1.2), c.path(path))
    e = c.add(
        path,
        title="إعلان صيانة البريد الإلكتروني",
        languages=["ar"],
        features=["scanned", "noise", "skew"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "img.email_maintenance", "يوم الجمعة 20 فبراير 2026", check="ocr_only", part="image")
    c.drawn(path, img)

    path = "images/org_chart.png"
    short = {code: DEPT[code].ar for code in DEPT}
    boxes: dict[str, tuple[str, str | None]] = {
        "ceo": (f"الرئيس التنفيذي\n{CEO_AR.replace('م. ', '')}", None),
        "coo": (f"نائب الرئيس للعمليات\n{COO_AR}", "ceo"),
        "fin": (short["FIN"], "ceo"),
        "hr": (short["HR"], "ceo"),
        "it": (short["IT"], "ceo"),
        "pmo": ("مكتب إدارة المشاريع", "ceo"),
        "ops": (short["OPS"], "coo"),
        "hse": ("الصحة والسلامة\nوالبيئة", "coo"),
    }
    img = render.org_chart(boxes)
    render.save_image(img, c.path(path))
    e = c.add(
        path,
        title="الهيكل التنظيمي",
        languages=["ar"],
        features=["diagram", "needs_vlm"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "img.org_hse", COO_AR, check="ocr_only", part="image")
    c.drawn(path, img)

    path = "images/receipt_88123.jpg"
    img = render.text_image(
        [
            ("مؤسسة الأفق للتوريدات", 40, True),
            ("فاتورة ضريبية مبسطة", 34, False),
            ("رقم الإيصال: 88123", 32, False),
            ("التاريخ: 2026-02-11", 32, False),
            ("", 20, False),
            ("قفازات سلامة × 50 ............ 1,250.00", 30, False),
            ("خوذات سلامة × 30 ............ 2,550.00", 30, False),
            ("ضريبة القيمة المضافة ............ 570.50", 30, False),
            ("", 20, False),
            ("الإجمالي شامل الضريبة: 4,370.50 ريال", 34, True),
        ],
        width=900,
        height=1300,
        margin=60,
        align="center",
    )
    render.save_image(render.scan_effect(img, c.rng, strength=1.4), c.path(path), quality=70)
    e = c.add(
        path,
        title="إيصال 88123",
        languages=["ar"],
        features=["scanned", "jpeg", "receipt"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "img.receipt_total", "4,370.50", check="ocr_only", part="image")
    c.drawn(path, img)

    path = "images/whiteboard_sprint14.tiff"
    img = render.text_image(
        [
            ("Sprint 14 goals", 64, True),
            ("", 30, False),
            ("- Finish API authentication", 46, False),
            ("- Load test the search endpoint", 46, False),
            ("- Deadline: 18 June 2026", 46, True),
        ],
        width=1600,
        height=1000,
        margin=90,
        bg="#f7f7f2",
    )
    render.save_image(render.scan_effect(img, c.rng, strength=0.8), c.path(path))
    e = c.add(
        path,
        title="Whiteboard - Sprint 14",
        languages=["en"],
        features=["photo_like", "tiff"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "img.sprint", "Deadline: 18 June 2026", check="ocr_only", part="image")
    c.drawn(path, img)

    path = "images/incidents_by_quarter_2025.png"
    img = render.bar_chart(
        "الحوادث المسجلة حسب الربع - 2025",
        ["الربع الأول", "الربع الثاني", "الربع الثالث", "الربع الرابع"],
        [5, 3, 4, 2],
    )
    render.save_image(img, c.path(path))
    e = c.add(
        path,
        title="الحوادث المسجلة حسب الربع 2025",
        languages=["ar"],
        features=["chart", "needs_vlm"],
        allowed_roles=PUBLIC,
    )
    c.place(e, "img.chart_q3", "الربع الثالث: 4", check="ocr_only", part="chart")
    c.drawn(path, img)
