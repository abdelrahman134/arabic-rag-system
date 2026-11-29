"""Plain-text family: legacy encodings, Markdown, logs, JSON, XML, HTML, unknown formats."""

from __future__ import annotations

import json
import random

from eval.generate_corpus.context import Corpus
from eval.generate_corpus.facts import DEPARTMENTS, PUBLIC
from eval.generate_corpus.manifest import FileEntry


def _write_lines(
    c: Corpus, path: str, lines: list[str], encoding: str, newline: str = "\n"
) -> None:
    data = newline.join(lines) + newline
    c.path(path).write_bytes(data.encode(encoding))  # raises if not encodable: intended


def _place_line(c: Corpus, e: FileEntry, fact: str, evidence: str, lines: list[str]) -> None:
    """Place a fact on the single line that contains ``evidence`` (1-based line numbers)."""
    hits = [i for i, line in enumerate(lines, start=1) if evidence in line]
    if len(hits) != 1:
        raise ValueError(f"{e.path}: evidence {evidence!r} found on lines {hits}")
    c.place(e, fact, evidence, line_start=hits[0], line_end=hits[0])


def build_all(c: Corpus) -> None:
    """Build every text-family file."""
    path = "text/it_helpdesk_faq.txt"
    lines = [
        "الأسئلة الشائعة - الدعم الفني",
        "",
        "س: ما رقم تحويلة الدعم الفني؟",
        "ج: رقم تحويلة الدعم الفني لإدارة تقنية المعلومات هو 2020، وتعمل على مدار ساعات الدوام.",
        "",
        "س: ما ساعات الدوام الرسمي؟",
        "ج: ساعات الدوام من الأحد إلى الخميس، من الساعة 7:30 صباحاً حتى الساعة 3:30 مساءً.",
        "",
        "س: كيف أعيد تعيين كلمة المرور؟",
        "ج: من خلال بوابة الخدمة الذاتية، أو بالتواصل مع الدعم الفني مع إبراز بطاقة الموظف.",
    ]
    _write_lines(c, path, lines, "utf-8")
    e = c.add(
        path,
        title="الأسئلة الشائعة - الدعم الفني",
        languages=["ar"],
        features=["utf-8"],
        allowed_roles=PUBLIC,
        encoding="utf-8",
    )
    _place_line(c, e, "txt.helpdesk", "هو 2020", lines)
    _place_line(c, e, "txt.hours", "من الساعة 7:30 صباحاً حتى الساعة 3:30 مساءً", lines)

    path = "text/parking_circular_2019_cp1256.txt"
    lines = [
        "تعميم إداري رقم 12 لعام 2019",
        "",
        "إلى جميع الموظفين،",
        "نود الإفادة بأن مواقف السيارات في المبنى B مخصصة للزوار فقط اعتباراً من تاريخه.",
        "ويرجى من الموظفين استخدام المواقف الخلفية.",
        "",
        "إدارة الخدمات العامة",
    ]
    _write_lines(c, path, lines, "cp1256", newline="\r\n")
    e = c.add(
        path,
        title="تعميم مواقف السيارات 2019",
        languages=["ar"],
        features=["encoding:windows-1256", "crlf"],
        allowed_roles=PUBLIC,
        encoding="cp1256",
    )
    _place_line(c, e, "txt.parking_visitors", "مواقف السيارات في المبنى B مخصصة للزوار", lines)

    path = "text/evacuation_notes_utf16.txt"
    lines = [
        "ملاحظات خطة الإخلاء",
        "نقطة التجمع في حالات الطوارئ هي موقف السيارات الشمالي.",
        "يتولى منسقو الطوابق التأكد من خلو المكاتب.",
    ]
    _write_lines(c, path, lines, "utf-16", newline="\r\n")
    e = c.add(
        path,
        title="ملاحظات خطة الإخلاء",
        languages=["ar"],
        features=["encoding:utf-16", "bom"],
        allowed_roles=PUBLIC,
        encoding="utf-16",
    )
    _place_line(c, e, "txt.assembly", "موقف السيارات الشمالي", lines)

    path = "text/no_smoking_notice_iso8859-6.txt"
    lines = [
        "تنبيه",
        "يمنع التدخين داخل جميع مباني الشركة.",
        "وتفرض غرامة قدرها 500 ريال على كل مخالف.",
    ]
    _write_lines(c, path, lines, "iso8859_6")
    e = c.add(
        path,
        title="تنبيه منع التدخين",
        languages=["ar"],
        features=["encoding:iso-8859-6"],
        allowed_roles=PUBLIC,
        encoding="iso8859_6",
    )
    _place_line(c, e, "txt.no_smoking", "غرامة قدرها 500 ريال", lines)

    path = "text/onboarding_guide.md"
    root = "Onboarding Guide / دليل الموظف الجديد"
    md = [
        f"# {root}",
        "",
        "Welcome to ESES. This guide covers your first weeks.",
        "",
        "## Probation period",
        "",
        "The probation period for new employees is 90 days from the start date.",
        "",
        "## بطاقة الموظف",
        "",
        "تستلم بطاقة الموظف من مكتب الأمن في المبنى A، الطابق الأرضي، في يوم العمل الأول.",
        "",
        "## Useful contacts",
        "",
        "| Service | Extension |",
        "|---|---|",
        "| IT helpdesk | 2020 |",
        "| HR | 2210 |",
    ]
    _write_lines(c, path, md, "utf-8")
    e = c.add(
        path,
        title="Onboarding Guide",
        languages=["en", "ar"],
        features=["markdown_headings", "mixed_language", "markdown_table"],
        allowed_roles=PUBLIC,
        encoding="utf-8",
    )
    c.place(
        e,
        "md.probation",
        "probation period for new employees is 90 days",
        section=f"{root} > Probation period",
    )
    c.place(
        e, "md.badge", "مكتب الأمن في المبنى A، الطابق الأرضي", section=f"{root} > بطاقة الموظف"
    )
    c.place(
        e,
        "txt.helpdesk",
        "| IT helpdesk | 2020 |",
        section=f"{root} > Useful contacts",
        part="table",
    )

    path = "text/backup_service.log"
    rng = random.Random(f"{c.seed}:log")
    log: list[str] = []
    for day in range(1, 6):
        for hh, mm in [(1, 0), (2, 15), (6, 30)]:
            ss = rng.randint(10, 59)
            ts = f"2026-02-{day:02d} {hh:02d}:{mm:02d}:{ss:02d}"
            if (day, hh) == (3, 2):
                log.append(
                    f"{ts} ERROR backup-job nightly backup failed: disk quota exceeded "
                    "on /srv/backup"
                )
                log.append(f"{ts} WARN  backup-job retry scheduled for 2026-02-03 04:00")
            elif hh == 2:
                log.append(
                    f"{ts} INFO  backup-job nightly backup completed in {rng.randint(38, 55)} min"
                )
            else:
                log.append(f"{ts} INFO  scheduler heartbeat ok")
    _write_lines(c, path, log, "utf-8")
    e = c.add(
        path,
        title="backup_service.log",
        languages=["en"],
        features=["log"],
        allowed_roles=PUBLIC,
        encoding="utf-8",
    )
    _place_line(c, e, "log.backup_fail", "disk quota exceeded", log)

    path = "text/departments.json"
    records = [
        {
            "code": d.code,
            "name_ar": d.ar,
            "name_en": d.en,
            "head": d.head_ar,
            "floor": d.floor,
            "extension": d.extension,
        }
        for d in DEPARTMENTS
    ]
    c.path(path).write_text(
        json.dumps({"organisation": "ESES", "departments": records}, ensure_ascii=False, indent=2)
        + "\n",
        "utf-8",
    )
    e = c.add(
        path,
        title="departments.json",
        languages=["ar", "en"],
        features=["json", "array_of_records"],
        allowed_roles=PUBLIC,
        encoding="utf-8",
    )
    c.place(e, "tbl.departments_json", '"extension"', part="table")

    path = "text/mail_system_config.xml"
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<systemConfig exported="2026-01-05">
  <mail>
    <server role="primary" host="mail01.eses.internal"/>
    <policy>
      <retentionDays>365</retentionDays>
      <maxAttachmentMB>25</maxAttachmentMB>
    </policy>
  </mail>
  <directory>
    <syncIntervalMinutes>30</syncIntervalMinutes>
  </directory>
</systemConfig>
"""
    c.path(path).write_text(xml, "utf-8")
    e = c.add(
        path,
        title="mail_system_config.xml",
        languages=["en"],
        features=["xml", "nested"],
        allowed_roles=PUBLIC,
        encoding="utf-8",
    )
    c.place(e, "xml.mail_retention", "<retentionDays>365</retentionDays>")

    path = "text/intranet_news.html"
    html = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<title>أخبار الشركة</title>
<style>/* banner: خصم الموظفين 30% لدى نادي اللياقة */ body { font-family: sans-serif; }</style>
<script>var banner = "خصم الموظفين 30% لدى نادي اللياقة"; console.log(banner);</script>
</head>
<body>
<nav><a href="/">الرئيسية</a> | <a href="/news">الأخبار</a></nav>
<h1>أخبار الشركة</h1>
<h2>جائزة التميز</h2>
<p>فازت شركة رمال الشرق للحلول الهندسية بجائزة التميز الهندسي لعام 2025
عن مشروع تحديث محطة التحلية.</p>
<h2>فعاليات قادمة</h2>
<p>يقام اليوم المفتوح للموظفين في شهر أبريل، وسيعلن عن التفاصيل لاحقاً.</p>
</body>
</html>
"""
    c.path(path).write_text(html, "utf-8")
    e = c.add(
        path,
        title="أخبار الشركة",
        languages=["ar"],
        features=["html", "script_and_style_to_strip"],
        allowed_roles=PUBLIC,
        encoding="utf-8",
    )
    c.place(
        e, "html.award", "بجائزة التميز الهندسي لعام 2025", section="أخبار الشركة > جائزة التميز"
    )

    path = "misc/offsite_planning.yaml"
    yaml_text = (
        "# Planning notes (unknown format for the ingestion pipeline)\n"
        "next_offsite:\n  location: AlUla\n  month: November 2026\n  attendees: management team\n"
        "owner: Layla Al-Otaibi\n"
    )
    c.path(path).write_text(yaml_text, "utf-8")
    e = c.add(
        path,
        title="offsite_planning.yaml",
        languages=["en"],
        features=["unknown_format", "plain_text_fallback"],
        allowed_roles=PUBLIC,
        encoding="utf-8",
    )
    c.place(e, "yaml.offsite", "location: AlUla")

    path = "misc/firmware_dump.bin"
    blob = random.Random(f"{c.seed}:bin").randbytes(4096)
    c.path(path).write_bytes(b"\x7fFWX\x00\x01" + blob)
    c.add(
        path,
        title="firmware_dump.bin",
        languages=["en"],
        features=["binary", "unknown_format"],
        allowed_roles=PUBLIC,
        expected_status="failed",
        expected_status_reason="unsupported binary format; no text could be extracted",
    )
