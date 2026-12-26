"""Synthetic Arabic scan pages with exact ground truth (Phase 33, phase 4).

Nine kinds, seven pages each: clean, poor scan, skewed, two columns, ruled table, stamp,
small text, mixed Arabic/English, Arabic-Indic digits. Pages are drawn at 300 dpi (A4) and
damaged like a scan; the text is generic office Arabic written for this benchmark.
NOT YET REVIEWED BY A NATIVE SPEAKER.
"""

from __future__ import annotations

import io
import random
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from eval.generate_corpus.context import (
    FONT_IMG_AR,
    FONT_IMG_AR_BOLD,
    FONT_LATIN,
)
from eval.generate_corpus.docx_tools import has_arabic

W, H = 2480, 3508  # A4 at 300 dpi
KINDS = ("clean", "poor", "skewed", "columns", "table", "stamp", "small", "mixed", "indic")
PER_KIND = 7
_INDIC = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

OPEN = (
    "عقدت اللجنة الفنية اجتماعها الدوري لمراجعة أعمال الصيانة في الموانئ الشمالية",
    "أصدرت الإدارة تعميمًا بشأن تنظيم المراسلات بين الأقسام المختلفة",
    "يوضح هذا التقرير نتائج التفتيش على المستودعات خلال الفترة الماضية",
    "تسلمت الإدارة طلبات الموردين الخاصة بتجهيز المكاتب الجديدة",
    "وافق المجلس على خطة تطوير شبكة الاتصالات في المقر الرئيسي",
    "بدأت أعمال تحديث أنظمة الإنذار في جميع المباني التابعة للمؤسسة",
    "أوصى فريق المراجعة بتحسين إجراءات حفظ الوثائق والسجلات القديمة",
)
MIDDLE = (
    "وقد حضر الاجتماع {a} عضوًا وتغيب عنه {b} أعضاء بعذر مقبول.",
    "وبلغت التكلفة الإجمالية {m} ريالًا بعد خصم نسبة {b}% من قيمة العقد.",
    "وتقرر تمديد المهلة حتى يوم {d} مع إخطار الجهات المعنية كتابيًا.",
    "ويشمل العمل فحص {a} مضخة واستبدال {b} صمامات تالفة.",
    "وسُجلت المعاملة برقم {n} وأحيلت إلى قسم الشؤون القانونية.",
    "ويلتزم كل موظف بتقديم تقريره قبل الساعة {b}:30 صباحًا من كل يوم أحد.",
    "وتحفظ النسخة الأصلية في الخزانة رقم {a} لمدة {b} سنوات.",
    "ولا يجوز صرف أي مبلغ يتجاوز {m} ريال إلا بتوقيع المدير المالي.",
    "وتبدأ المرحلة التالية من المشروع في {d} بإشراف المهندس المقيم.",
    "وأفادت غرفة العمليات بأن مستوى المياه انخفض بمقدار {b} أمتار.",
    "وتؤكد الإدارة أهمية الالتزام بتعليمات السلامة أثناء تفريغ الشحنات.",
    "ويرجى مراجعة الملحق المرفق لمعرفة تفاصيل توزيع المهام بين الفرق.",
)
HEADS = (
    "محضر اجتماع اللجنة الفنية",
    "تعميم إداري",
    "تقرير التفتيش الشهري",
    "طلب شراء",
    "قرار مجلس الإدارة",
    "خطة التحديث",
    "ملاحظات المراجعة",
)
MIXED = (
    "يستخدم القسم برنامج Asset Manager 4.2 لمتابعة الأعطال.",
    "ترسل الطلبات إلى البريد support@example.org قبل نهاية الدوام.",
    "تم تركيب جهاز Cisco C9300 في غرفة الخوادم رقم {a}.",
    "راجع الوثيقة ISO 9001:2015 والملحق B-{a} للتفاصيل.",
    "رقم أمر الشراء PO-2026-{n} بتاريخ {d}.",
    "Please return the signed form to the Records Office before {d}.",
)
ITEMS = (
    "مضخة مياه",
    "كابل نحاسي",
    "لوحة تحكم",
    "محرك كهربائي",
    "صمام أمان",
    "فلتر هواء",
    "بطارية جافة",
    "مصباح إنارة",
    "خزان وقود",
    "جهاز قياس",
)
UNITS = ("قطعة", "متر", "صندوق", "لتر")


@dataclass
class Page:
    """One page and what is really on it."""

    pid: str
    kind: str
    image: Image.Image
    #: text blocks in reading order (a table is one block with cells in ``rows``)
    blocks: list[str]
    rows: list[list[str]] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.blocks)


def _font(size: int, arabic: bool, bold: bool = False, alt: bool = False) -> ImageFont.FreeTypeFont:
    path = (FONT_IMG_AR_BOLD if bold else FONT_IMG_AR) if arabic else FONT_LATIN
    if alt and arabic and not bold:
        path = FONT_IMG_AR.parent / "NotoNaskhArabic-Regular.ttf"
    return ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.RAQM)


def _fill(r: random.Random, t: str) -> str:
    return t.format(
        a=r.randint(11, 98),
        b=r.randint(3, 9),
        m=f"{r.randint(12, 980)},{r.randint(100, 999)}",
        d=f"{r.randint(1, 28)}/{r.randint(1, 12)}/2026",
        n=r.randint(10000, 99999),
    )


def _para(r: random.Random, n: int, mixed: bool = False) -> str:
    body = r.sample(MIDDLE, n)
    if mixed:
        body = [x for p in zip(r.sample(MIXED[:5], min(n, 5)), body, strict=False) for x in p]
    return " ".join([r.choice(OPEN) + ".", *(_fill(r, x) for x in body)])


class _Canvas:
    def __init__(self, r: random.Random, size: int, alt: bool) -> None:
        self.im = Image.new("L", (W, H), 252)
        self.d = ImageDraw.Draw(self.im)
        self.r, self.size, self.alt, self.y = r, size, alt, 260

    def write(
        self, text: str, x0: int, x1: int, size: int | None = None, bold: bool = False
    ) -> str:
        """Wrap and draw a paragraph; returns it line by line as drawn."""
        size = size or self.size
        ar = has_arabic(text)
        f = _font(size, ar, bold, self.alt)
        kw = {"direction": "rtl", "language": "ar"} if ar else {}
        lines: list[str] = []
        cur = ""
        for w in text.split():
            t = f"{cur} {w}".strip()
            if self.d.textlength(t, font=f, **kw) > x1 - x0 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = t
        lines.append(cur)
        for line in lines:
            x = x1 - self.d.textlength(line, font=f, **kw) if ar else x0
            self.d.text((x, self.y), line, font=f, fill=25, **kw)
            self.y += int(size * 1.75)
        self.y += int(size * 0.6)
        return "\n".join(lines)


def _table(c: _Canvas, r: random.Random) -> list[list[str]]:
    rows = [["م", "الصنف", "الكمية", "الوحدة", "السعر"]]
    for i, item in enumerate(r.sample(ITEMS, r.randint(5, 8)), 1):
        rows.append(
            [
                str(i),
                item,
                str(r.randint(2, 480)),
                r.choice(UNITS),
                f"{r.randint(15, 9800)}.{r.choice(('00', '50', '25'))}",
            ]
        )
    widths = [160, 640, 340, 340, 420]
    x1, y0, rh = W - 280, c.y + 20, 110
    for i, row in enumerate(rows):
        x = x1
        for cell, w in zip(row, widths, strict=True):
            c.d.rectangle((x - w, y0 + i * rh, x, y0 + (i + 1) * rh), outline=30, width=4)
            ar = has_arabic(cell)
            f = _font(46, ar, bold=i == 0)
            kw = {"direction": "rtl", "language": "ar"} if ar else {}
            tw = c.d.textlength(cell, font=f, **kw)
            c.d.text((x - w / 2 - tw / 2, y0 + i * rh + 22), cell, font=f, fill=25, **kw)
            x -= w
    c.y = y0 + len(rows) * rh + 90
    return rows


def _damage(im: Image.Image, r: random.Random, kind: str) -> Image.Image:
    level = {"poor": 1.0}.get(kind, 0.3)
    angle = {"skewed": r.choice((-1, 1)) * r.uniform(1.2, 3.5), "clean": 0.0}.get(
        kind, r.uniform(-0.25, 0.25)
    )
    g = im.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=248)
    n = np.random.default_rng(r.randint(0, 2**31))
    a = np.asarray(g, dtype=np.float32)
    if kind == "poor":
        a = 105 + a * 0.5 - np.linspace(0, 55, W, dtype=np.float32)[None, :]
        a[n.random(a.shape) < 0.002] = 40
    a = a + n.normal(0, 5 + 14 * level, size=a.shape)
    g = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    g = g.filter(ImageFilter.GaussianBlur(0.4 + 1.1 * level))
    buf = io.BytesIO()
    g.save(buf, "JPEG", quality=45 if kind == "poor" else 82)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def make(kind: str, i: int) -> Page:
    """Page ``i`` of ``kind``; the same arguments always give the same page."""
    r = random.Random(f"p33-{kind}-{i}")
    c = _Canvas(r, 34 if kind == "small" else 54, alt=i % 2 == 1)
    left, right = 280, W - 280
    blocks = [c.write(r.choice(HEADS), left, right, 76, bold=True)]
    rows: list[list[str]] = []
    if kind == "columns":
        top, mid = c.y + 30, W // 2
        for x0, x1 in ((mid + 70, right), (left, mid - 70)):  # right column first
            c.y = top
            blocks += [c.write(_para(r, 3), x0, x1, 46) for _ in range(2)]
    elif kind == "table":
        blocks.append(c.write(_para(r, 1), left, right))
        rows = _table(c, r)
        blocks.append("\n".join(" ".join(x) for x in rows))
        blocks.append(c.write(_para(r, 1), left, right))
    else:
        n = 5 if kind == "small" else 3
        blocks += [c.write(_para(r, 3, kind == "mixed"), left, right) for _ in range(n)]
        if kind == "mixed":
            blocks.append(c.write(_fill(r, MIXED[5]), left, right, 46))
    if kind == "indic":
        # drawn again with Arabic-Indic digits
        blocks = [b.translate(_INDIC) for b in blocks]
        c = _Canvas(r, 54, alt=i % 2 == 1)
        blocks = [
            c.write(b.replace("\n", " "), left, right, 76 if j == 0 else None, j == 0)
            for j, b in enumerate(blocks)
        ]
    if kind == "stamp":
        stamp = Image.new("L", (620, 620), 255)
        d = ImageDraw.Draw(stamp)
        d.ellipse((10, 10, 610, 610), outline=95, width=12)
        d.ellipse((70, 70, 550, 550), outline=95, width=6)
        d.text((180, 260), "صورة طبق الأصل", font=_font(58, True, True), fill=95, direction="rtl")
        stamp = stamp.rotate(r.uniform(-25, 25), fillcolor=255)
        at = (r.randint(350, 900), r.randint(900, max(901, min(c.y, 2400))))
        c.im.paste(
            Image.fromarray(
                np.minimum(
                    np.asarray(stamp), np.asarray(c.im.crop((*at, at[0] + 620, at[1] + 620)))
                )
            ),
            at,
        )
    return Page(f"{kind}_{i}", kind, _damage(c.im, r, kind), blocks, rows)
