"""Quality scoring, Arabic repairs, and the fallback-chain routing of the quality stage.

The stage test uses a stub OCR engine to verify ROUTING (which unit goes to which path,
when needs_review is set). OCR accuracy itself is measured by eval/ocr_benchmark.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app.ingestion.ocr import OCRResult, clean_ocr_text, limit_pixels, strip_repetition
from app.ingestion.quality import assess, repair_arabic, repair_payload, reversed_words

CLEAN_AR = "يستحق الموظف إجازة سنوية مدتها 30 يوماً براتب كامل عن كل سنة خدمة."


@pytest.mark.parametrize(
    ("broken", "fixed"),
    [
        ("مدتها 30 امويً", "مدتها 30 يوماً"),
        ("المشاريع، اءدبً من التصميم", "المشاريع، بدءاً من التصميم"),
        ("بنمو قدره %10 عن عام ،2024 مدفوعة", "بنمو قدره 10% عن عام 2024، مدفوعة"),
        ("عقد رقم -2026-118C", "عقد رقم C-2026-118"),
        ("نموذج -07PRC مع", "نموذج PRC-07 مع"),
        # measured on the full-corpus run (eval/reports/phase2_ingestion_*.md)
        ("المشاريع، ا ءدب ً من التصميم", "المشاريع، بدءاً من التصميم"),
        ("قطاع واحد ا رابتعا ً من عام .2027", "قطاع واحد اعتباراً من عام 2027."),
        (
            ") ( ) أبرم العقد بين الطرف الأول والطرف ( الثاني.",
            "أبرم العقد بين الطرف الأول والطرف الثاني.",
        ),
    ],
)
def test_repairs_fix_measured_pdf_defects(broken: str, fixed: str) -> None:
    assert repair_arabic(broken)[0] == fixed


@pytest.mark.parametrize(
    "text",
    [CLEAN_AR, "شيئاً ما", "Growth was 10% in 2024; code AB-12.", "درجة الحرارة -5 مئوية", "سعره %"],
)
def test_repairs_leave_correct_text_alone(text: str) -> None:
    assert repair_arabic(text)[0] == text


@pytest.mark.parametrize(
    "text",
    ["(الطرف الأول)", "الإصدار .5 من الدليل", "قارن ( أ ) مع ( ب )", "عام .2027 كان"],
)
def test_pdf_layout_repairs_need_the_exact_defect(text: str) -> None:
    # attached or well-formed brackets, decimals mid-line: untouched
    assert repair_arabic(text)[0] == text


def test_pdf_only_repairs_are_not_applied_to_office_text() -> None:
    text = "قطاع واحد ا رابتعا ً من عام .2027 ( مرفق )"
    assert repair_arabic(text, pdf=False)[0] == text
    blocks, n = repair_payload([{"kind": "paragraph", "text": text}], pdf=False)
    assert n == 0 and blocks[0]["text"] == text


def test_repair_payload_covers_table_cells() -> None:
    blocks, n = repair_payload([{"kind": "table", "rows": [["مدتها", "30 امويً"]]}])
    assert n == 1 and blocks[0]["rows"][0][1] == "30 يوماً"


def test_assess_signals() -> None:
    assert assess(CLEAN_AR).ok
    pres = "ﺗﻌﻤﻴﻢ ﺑﺸﺄﻥ ﺳﺎﻋﺎﺕ ﺍﻟﻌﻤﻞ ﺍﻟﺼﻴﻔﻴﺔ"
    assert not assess(pres).ok and "presentation-form glyphs" in assess(pres).reasons
    moj = "Ø§Ù„Ø³ÙŠØ§Ø³Ø© Ø§Ù„Ø¹Ø§Ù…Ø©"
    assert not assess(moj).ok
    rev = "ةسايسلا ةماعلا امويً ىرخأ ةدام"
    assert reversed_words(rev)[0] >= 3 and not assess(rev).ok
    assert not assess("").ok
    page = assess("صفحة 3", page_area_pt2=612 * 792, min_chars_per_page=30)
    assert "very little text on page" in page.reasons


def test_ocr_helpers() -> None:
    assert clean_ocr_text("\u200eabc\u200f  \nد  ") == "abc\nد"
    text, looped = strip_repetition("a\nb\nb\nb\nb\nb\nc")
    assert looped and text == "a\nb\nb\nb"
    big = Image.new("RGB", (4000, 3000))
    assert limit_pixels(big, 2_400_000).size[0] * limit_pixels(big, 2_400_000).size[1] <= 2_400_000
    small_page = Image.new("RGB", (600, 800))
    assert limit_pixels(small_page, 2_400_000, page_like_upscale=True).size[0] > 600


# ------------------------------------------------------------------ stage routing (DB)
class StubOCR:
    """Returns fixed text per image size; records calls."""

    name = "stub-ocr"

    def __init__(self, text: str) -> None:
        self.text, self.calls = text, 0

    def read(self, image: Image.Image) -> OCRResult:
        self.calls += 1
        return OCRResult(self.text, self.name, 0.01)


def _run(db_settings: Any, tmp_path: Path, name: str, data: bytes, ocr_text: str) -> Any:
    from sqlalchemy import select

    from app.db.models import Unit
    from app.db.session import session_scope
    from app.ingestion.stages.parse import ParseStage
    from app.ingestion.stages.quality import QualityStage
    from tests.test_ingestion_foundation import _pipeline, _register

    src = tmp_path / "in" / name
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(data)
    r = _register(db_settings, src, name)
    ocr = StubOCR(ocr_text)
    stage = QualityStage(lambda: ocr, lambda: None)
    _pipeline(db_settings, [ParseStage(), stage]).run(r.version_id)
    with session_scope(db_settings) as s:
        units = s.scalars(select(Unit).where(Unit.version_id == r.version_id)).all()
        return [
            (u.extraction_path.value, u.needs_review, u.markdown, u.quality_score) for u in units
        ], ocr.calls


def _png(tmp_path: Path) -> bytes:
    p = tmp_path / "img.png"
    Image.new("RGB", (400, 200), "white").save(p)
    return p.read_bytes()


def test_image_with_readable_ocr_is_ocr_path(db_settings: Any, tmp_path: Path) -> None:
    units, calls = _run(db_settings, tmp_path, "notice.png", _png(tmp_path), CLEAN_AR)
    assert calls == 1 and units[0][0] == "ocr" and not units[0][1] and "إجازة" in units[0][2]


def test_unreadable_image_needs_review(db_settings: Any, tmp_path: Path) -> None:
    units, _ = _run(db_settings, tmp_path, "blank.png", _png(tmp_path), "")
    path, review, _, score = units[0]
    assert review and path == "none" and score == 0.0


def test_clean_text_file_stays_direct(db_settings: Any, tmp_path: Path) -> None:
    units, calls = _run(db_settings, tmp_path, "a.txt", CLEAN_AR.encode(), "unused")
    assert calls == 0 and units[0][0] == "direct" and not units[0][1]


def test_rerun_is_idempotent(db_settings: Any, tmp_path: Path) -> None:
    from sqlalchemy import select

    from app.db.models import ExtractionAttempt, IngestJob, Unit
    from app.db.session import session_scope
    from app.ingestion.stages.parse import ParseStage
    from app.ingestion.stages.quality import QualityStage
    from tests.test_ingestion_foundation import _pipeline, _register

    src = tmp_path / "in" / "x.png"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(_png(tmp_path))
    r = _register(db_settings, src, "x")
    stage = QualityStage(lambda: StubOCR(CLEAN_AR), lambda: None)
    _pipeline(db_settings, [ParseStage(), stage]).run(r.version_id)
    with session_scope(db_settings) as s:
        job = s.scalar(select(IngestJob).where(IngestJob.version_id == r.version_id))
        assert job is not None
        job.completed_stage = "parse"  # resume at quality
    _pipeline(db_settings, [ParseStage(), stage]).run(r.version_id)
    with session_scope(db_settings) as s:
        u = s.scalars(select(Unit).where(Unit.version_id == r.version_id)).one()
        assert u.markdown.count("إجازة") == 1  # not appended twice
        assert s.query(ExtractionAttempt).filter_by(unit_id=u.id, path="ocr").count() == 1


def test_paragraph_repetition_guard() -> None:
    para = "العمود الأول يمثل الحوادث المسجلة في الربع الأول ويظهر العدد خمسة"
    text, looped = strip_repetition(f"مقدمة\n{para}\nسطر آخر\n{para}\nالمزيد")
    assert looped and text == f"مقدمة\n{para}\nسطر آخر"


def test_tables_stage_writes_duckdb_and_registry(db_settings: Any, tmp_path: Path) -> None:
    import duckdb
    from sqlalchemy import select

    from app.db.models import TableRecord, Unit
    from app.db.session import session_scope
    from app.ingestion.stages.parse import ParseStage
    from app.ingestion.stages.quality import QualityStage
    from app.ingestion.stages.tables import TablesStage, duckdb_key
    from app.services.storage import LocalStorage
    from tests.test_ingestion_foundation import _pipeline, _register

    src = tmp_path / "in" / "cities.csv"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("تقرير المدن\n\nالمدينة,العدد\nالرياض,5\nجدة,3\nالإجمالي,8\n", "utf-8")
    r = _register(db_settings, src, "cities")
    stages = [ParseStage(), QualityStage(lambda: StubOCR(""), lambda: None), TablesStage()]
    _pipeline(db_settings, stages).run(r.version_id)
    with session_scope(db_settings) as s:
        rec = s.scalars(select(TableRecord).where(TableRecord.version_id == r.version_id)).one()
        assert rec.row_count == 3 and "is_total_row" in rec.schema_description
        assert "تقرير المدن" in rec.schema_description  # title row kept as caption
        unit = s.scalars(select(Unit).where(Unit.version_id == r.version_id)).one()
        table_block = next(b for b in unit.blocks if b["kind"] == "table")
        assert table_block["tables"][0]["table"] == "u1_t1"
    db = LocalStorage(db_settings.storage_root).local_path(duckdb_key(r.version_id))
    con = duckdb.connect(str(db), read_only=True)
    assert con.execute('SELECT sum("العدد") FROM u1_t1 WHERE NOT is_total_row').fetchone() == (8,)


PROSE_AR = (
    "تعمل الشركة على تطوير منظومة متكاملة لإدارة الأصول الهندسية بما يضمن رفع كفاءة "
    "التشغيل وخفض تكاليف الصيانة على المدى الطويل. كما تواصل الشركة الاستثمار في تأهيل "
    "الكوادر الوطنية وتوفير بيئة عمل آمنة ومحفزة للإبداع والابتكار في جميع مواقعها. "
    "وتلتزم الإدارة بتطبيق أعلى معايير الجودة والسلامة في جميع مراحل تنفيذ المشاريع "
    "من التصميم وحتى التسليم النهائي للعميل وفق الخطة المعتمدة."
)


def test_fully_reversed_arabic_is_rejected_even_without_marker_letters() -> None:
    import re

    cluster = re.compile("[^ً-ٰٟ][ً-ٰٟ]*")
    reversed_text = re.sub(
        "[ء-ي]+", lambda m: "".join(reversed(cluster.findall(m.group(0)))), PROSE_AR
    )
    assert assess(PROSE_AR).ok
    q = assess(reversed_text)
    assert not q.ok and "reversed Arabic text (definite article at word end)" in q.reasons
    # the word-level repair fixes only marker words; the rest stays reversed and rejected
    assert not assess(repair_arabic(reversed_text)[0]).ok


def test_random_arabic_letters_are_rejected() -> None:
    import random

    rng = random.Random(7)
    letters = [chr(c) for c in range(0x0628, 0x063B)]
    gibberish = "".join(c if c.isspace() else rng.choice(letters) for c in PROSE_AR)
    q = assess(gibberish)
    assert not q.ok and "no Arabic definite articles (gibberish or wrong encoding)" in q.reasons


def test_random_symbol_noise_is_rejected() -> None:
    import random

    rng = random.Random(3)
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789#$%&*+-=<>?@[]^_{}~|\\/"
    noise = "".join(c if c.isspace() else rng.choice(alphabet) for c in PROSE_AR)
    q = assess(noise)
    assert not q.ok
    assert "symbols inside words (random characters / broken font mapping)" in q.reasons
    # codes, amounts, e-mail addresses and dates in real text are not noise
    real = (
        PROSE_AR + " نموذج PRC-07 بقيمة 1,250.00 ريال، العقد C-2026-118 بتاريخ "
        "2026-02-11، للتواصل it.support@eses.example أو الرابط https://eses.example/a."
    )
    assert assess(real).ok


def test_short_damaged_pages_are_rejected() -> None:
    import random

    short = (
        "دمج إدارتي العمليات والصحة والسلامة والبيئة في قطاع واحد باسم قطاع العمليات "
        "والسلامة اعتباراً من عام 2027 وفق خطة إعادة الهيكلة المعتمدة."
    )
    assert assess(short).ok
    rng = random.Random(5)
    letters = [chr(c) for c in range(0x0628, 0x063B)]
    assert not assess("".join(c if c.isspace() else rng.choice(letters) for c in short)).ok
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789#$%&*+-=<>?@[]^_{}~|\\/"
    assert not assess("".join(c if c.isspace() else rng.choice(alphabet) for c in short)).ok


def test_systemic_reversal_is_not_repaired() -> None:
    from app.ingestion.quality import repair_trustworthy

    assert repair_trustworthy("المشاريع، اءدبً من التصميم " + PROSE_AR)  # sporadic: repair
    words = PROSE_AR.split()
    reversed_text = " ".join(w[::-1] for w in words)
    assert not repair_trustworthy(reversed_text)


def test_second_extractor_does_not_patch_systemic_reversal(tmp_path: Path) -> None:
    from app.ingestion.quality import repair_trustworthy

    reversed_text = " ".join(w[::-1] for w in PROSE_AR.split())
    # what _second_extractors scores when the raw text layer is reversed: unrepaired
    assert not repair_trustworthy(reversed_text)
    assert not assess(reversed_text).ok
