"""Exact things written in a question: identifiers, dates and numbers.

This is the only place that uses patterns, and it never decides what a question means.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field

from app.ssb.identity import imo_check_digit

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_MONTH_NAMES = (
    ("january", "jan", "يناير", "كانون الثاني"),
    ("february", "feb", "فبراير", "شباط"),
    ("march", "mar", "مارس", "آذار"),
    ("april", "apr", "أبريل", "ابريل", "إبريل", "نيسان"),
    ("may", "مايو", "أيار"),
    ("june", "jun", "يونيو", "يونيه", "حزيران"),
    ("july", "jul", "يوليو", "يوليه", "تموز"),
    ("august", "aug", "أغسطس", "اغسطس", "آب"),
    ("september", "sept", "sep", "سبتمبر", "أيلول"),
    ("october", "oct", "أكتوبر", "اكتوبر", "تشرين الأول"),
    ("november", "nov", "نوفمبر", "تشرين الثاني"),
    ("december", "dec", "ديسمبر", "كانون الأول"),
)
MONTH = {n: i for i, names in enumerate(_MONTH_NAMES, 1) for n in names}
_M = "|".join(sorted(map(re.escape, MONTH), key=len, reverse=True))
# Arabic joins one-letter words to the next token ("و60", "ب27.5"): only Latin letters and
# digits make a number part of a longer code.
_B, _E = r"(?<![A-Za-z0-9_])", r"(?![A-Za-z0-9_])"
_DATES = (
    ("ymd", re.compile(rf"{_B}(\d{{4}})[-/](\d{{1,2}})[-/](\d{{1,2}}){_E}")),
    ("dmy", re.compile(rf"{_B}(\d{{1,2}})[/](\d{{1,2}})[/](\d{{4}}){_E}")),
    (
        "dMy",
        re.compile(
            rf"{_B}(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_M})[,،]?\s+(\d{{4}}){_E}", re.I
        ),
    ),
    ("Mdy", re.compile(rf"{_B}({_M})\s+(\d{{1,2}})(?:st|nd|rd|th)?[,،]?\s+(\d{{4}}){_E}", re.I)),
    ("My", re.compile(rf"(?<![A-Za-z])({_M})[,،]?\s+(\d{{4}}){_E}", re.I)),
    ("ym", re.compile(rf"{_B}(\d{{4}})-(\d{{1,2}})(?![-\d\w])")),
    ("M", re.compile(rf"(?<![A-Za-z])(?!may\b|mar\b|sep\b)({_M}){_E}", re.I)),
)
# A range that writes the month or the year once ("8-14 Nov 2026", "من 8 إلى 14 نوفمبر 2026")
# is written out in full before the dates are read, so that no end of it is lost.
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_DASH = r"\s*[-\u2010-\u2015\u2212]\s*"
_TO = (
    rf"(?:{_DASH}|\s+(?:to|until|till|through)\s+(?:the\s+)?"
    r"|\s+(?:إلى|الى|حتى|لغاية|لحد)\s+(?:يوم\s+)?|\s+لـ?\s*)"
)
_AND = r"(?:\s+and\s+(?:the\s+)?|\s+و\s*)"
_BETWEEN = r"(?P<between>(?:between|بين)\s+(?:the\s+|يوم\s+)?)"
_JOIN = rf"(?P<join>{_TO}|{_AND})"
_YEAR = rf"[,،]?\s+(?P<y>\d{{4}}){_E}"
_RANGES = tuple(
    re.compile(p, re.I)
    for p in (
        # 8 Nov to 14 Nov 2026
        rf"{_B}(?P<d1>{_DAY})\s+(?:of\s+)?(?P<m1>{_M}){_JOIN}"
        rf"(?P<d2>{_DAY})\s+(?:of\s+)?(?P<m2>{_M}){_YEAR}",
        # Nov 8 to Nov 14, 2026
        rf"{_B}(?P<m1>{_M})\s+(?P<d1>{_DAY}){_JOIN}(?P<m2>{_M})\s+(?P<d2>{_DAY}){_YEAR}",
        # 8 Nov 2026 to 14 Nov
        rf"{_B}(?P<d1>{_DAY})\s+(?:of\s+)?(?P<m1>{_M}){_YEAR}{_JOIN}"
        rf"(?P<d2>{_DAY})\s+(?:of\s+)?(?P<m2>{_M}){_E}(?![,،]?\s+\d{{4}})",
        # 8-14 Nov 2026; "and" makes a range only after "between"
        rf"{_B}(?P<d1>{_DAY})(?P<join>{_TO})(?P<d2>{_DAY})\s+(?:of\s+)?(?P<m2>{_M}){_YEAR}",
        rf"{_BETWEEN}(?P<d1>{_DAY})(?P<join>{_AND})(?P<d2>{_DAY})\s+(?:of\s+)?(?P<m2>{_M}){_YEAR}",
        # Nov 8-14, 2026
        rf"{_B}(?P<m2>{_M})\s+(?P<d1>{_DAY})(?P<join>{_TO})(?P<d2>{_DAY}){_YEAR}",
        rf"{_BETWEEN}(?P<m2>{_M})\s+(?P<d1>{_DAY})(?P<join>{_AND})(?P<d2>{_DAY}){_YEAR}",
        # 8/11 - 14/11/2026, 8-14/11/2026
        rf"{_B}(?<!/)(?P<d1>\d{{1,2}})(?:/(?P<m1>\d{{1,2}}))?(?P<join>{_TO})"
        rf"(?P<d2>\d{{1,2}})/(?P<m2>\d{{1,2}})/(?P<y>\d{{4}}){_E}",
        rf"{_BETWEEN}(?P<d1>\d{{1,2}})(?:/(?P<m1>\d{{1,2}}))?(?P<join>{_AND})"
        rf"(?P<d2>\d{{1,2}})/(?P<m2>\d{{1,2}})/(?P<y>\d{{4}}){_E}",
    )
)
#: "27.5, 33.0" or "27.5N 33.0E": both parts need decimals or a hemisphere letter
_COORDS = re.compile(
    r"(?<![\d.])(-?\d{1,3}(?:\.\d+)?)\s*°?\s*([NS])?\s*[,،/ ]\s*"
    r"(-?\d{1,3}(?:\.\d+)?)\s*°?\s*([EW])?(?![\d.]*\d)(?![A-Za-z])",
    re.I,
)
_RECORD = re.compile(r"\b[a-z]+(?:_[a-z]+)*:[A-Za-z0-9][A-Za-z0-9:.\-]*", re.I)


@dataclass
class Slots:
    """What was found, in question order, and the question with it masked."""

    mmsi: list[str] = field(default_factory=list)
    imo: list[str] = field(default_factory=list)
    invalid_ids: list[str] = field(default_factory=list)
    records: list[str] = field(default_factory=list)
    #: (from, to) ISO days; a month is its first and last day
    dates: list[tuple[str, str]] = field(default_factory=list)
    #: months named without a year (1-12)
    bare_months: list[int] = field(default_factory=list)
    numbers: list[float] = field(default_factory=list)
    #: latitude, longitude pairs in question order
    coords: list[tuple[float, float]] = field(default_factory=list)
    #: identifiers replaced by spaces, dates by DATE, numbers by NUM
    masked: str = ""
    #: only identifiers and dates removed (names and numbers still readable)
    residual: str = ""

    @property
    def period(self) -> tuple[str, str] | None:
        """The span covered by every date in the question."""
        if not self.dates:
            return None
        return min(d[0] for d in self.dates), max(d[1] for d in self.dates)


def _iso(y: int, m: int, d: int) -> str | None:
    if not 1 <= m <= 12 or not 1 <= d <= calendar.monthrange(y, m)[1]:
        return None
    return f"{y:04d}-{m:02d}-{d:02d}"


def _span(kind: str, g: tuple[str, ...]) -> tuple[str, str] | None:
    if kind in ("ymd", "dmy", "dMy", "Mdy"):
        y, m, d = {
            "ymd": lambda: (int(g[0]), int(g[1]), int(g[2])),
            "dmy": lambda: (int(g[2]), int(g[1]), int(g[0])),
            "dMy": lambda: (int(g[2]), MONTH[g[1].lower()], int(g[0])),
            "Mdy": lambda: (int(g[2]), MONTH[g[0].lower()], int(g[1])),
        }[kind]()
        day = _iso(y, m, d)
        return (day, day) if day else None
    y, m = (int(g[1]), MONTH[g[0].lower()]) if kind == "My" else (int(g[0]), int(g[1]))
    first = _iso(y, m, 1)
    return (first, f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}") if first else None


def _month(name: str) -> int:
    return int(name) if name.isdigit() else MONTH[name.lower()]


def _in_full(m: re.Match[str]) -> str:
    """The range with a complete date at both ends; unchanged when it is not a range of days."""
    g = m.groupdict()
    y, m2 = int(g["y"]), _month(g["m2"])
    m1 = _month(g["m1"]) if g.get("m1") else m2
    d1, d2 = (int(re.sub(r"\D", "", g[k])) for k in ("d1", "d2"))
    year_after = m.start("y") > m.start("d2")
    y1 = y - 1 if year_after and (m1, d1) > (m2, d2) and m1 != m2 else y
    y2 = y + 1 if not year_after and (m1, d1) > (m2, d2) and m1 != m2 else y
    a, b = _iso(y1, m1, d1), _iso(y2, m2, d2)
    if a is None or b is None or a > b:
        return m.group(0)
    return f"{g.get('between') or ''}{a} {g['join'].strip()} {b}"


_THOUSANDS = re.compile(r"(?<![\w.,])(\d+(?:\.\d+)?)(?:[kK]| ?(?:ألف|الف|آلاف|thousand))(?!\w)")


def numbers_in(text: str) -> list[float]:
    """Free-standing numbers, in order; "50k" and "50 ألف" are 50000."""
    text = _THOUSANDS.sub(lambda m: f"{float(m.group(1)) * 1000:.0f}", text)
    return [
        float(x.replace(",", ""))
        for x in re.findall(
            r"(?<![A-Za-z0-9_.])\d+(?:,\d{3})*(?:\.\d+)?(?=(?:km|nm|h|hrs?|min|m|t|kn|kts?|knots|tons?|tonnes)\b|(?![A-Za-z0-9_]))",
            text,
        )
    ]


#: Numbers written as words. They only confirm a number that was read; they are not extracted.
_WORDS = {
    n: i
    for i, names in enumerate(
        (
            "one واحد واحدة",
            "two twice اثنين اثنان اثنتين مرتين",
            "three ثلاث ثلاثة تلات تلاتة",
            "four أربع أربعة اربع اربعة",
            "five خمس خمسة",
            "six ست ستة",
            "seven سبع سبعة",
            "eight ثمان ثماني ثمانية تمن تمانية",
            "nine تسع تسعة",
            "ten عشر عشرة",
            "eleven",
            "twelve dozen",
        ),
        1,
    )
    for n in names.split()
} | {"twenty": 20, "عشرين": 20, "عشرون": 20, "thirty": 30, "ثلاثين": 30, "fifty": 50, "خمسين": 50,
     "hundred": 100, "مئة": 100, "مائة": 100, "ألف": 1000}  # fmt: skip
_DUAL = re.compile(r"[\u0621-\u064a]{2,}(?:تين|ين|تان|ان)$")


def numbers_said(text: str) -> set[float]:
    """Every number in the text, in digits, as a word or as an Arabic dual (سفينتين)."""
    out = set(numbers_in(text.translate(DIGITS)))
    for w in re.findall(r"\w+", text.lower()):
        for form in (w, w.removeprefix("و"), w.removeprefix("ال"), w.removeprefix("ب")):
            if form in _WORDS:
                out.add(float(_WORDS[form]))
        if _DUAL.search(w):
            out.add(2.0)
    return out


def extract(question: str) -> Slots:
    """Identifiers, record ids, dates, numbers."""
    s = Slots()
    q = question.translate(DIGITS)

    def record(m: re.Match[str]) -> str:
        s.records.append(m.group(0).rstrip(".:-"))
        return " RECORD "

    q = _RECORD.sub(record, q)
    for written in _RANGES:
        q = written.sub(_in_full, q)
    found: list[tuple[int, tuple[str, str]]] = []
    for kind, pat in _DATES:

        def date(m: re.Match[str], kind: str = kind) -> str:
            if kind == "M":
                s.bare_months.append(MONTH[m.group(1).lower()])
                return " " + "\x02" + " " * (len(m.group(0)) - 1)
            span = _span(kind, m.groups())
            if span is None:
                return m.group(0)
            found.append((m.start(), span))
            return "\x01" + " " * (len(m.group(0)) - 1)  # keep offsets for ordering

        q = pat.sub(date, q)
    s.dates = [d for _, d in sorted(found)]

    def coord(m: re.Match[str]) -> str:
        lat, ns, lon, ew = float(m.group(1)), m.group(2), float(m.group(3)), m.group(4)
        lat = -lat if (ns or "").lower() == "s" else lat
        lon = -lon if (ew or "").lower() == "w" else lon
        exact = ("." in m.group(1) and "." in m.group(3)) or (ns and ew)
        if not exact:
            return m.group(0)
        if abs(lat) > 90 or abs(lon) > 180:
            return " PLACE "  # read as a place; the answer asks for valid coordinates
        s.coords.append((lat, lon))
        return " PLACE "

    q = _COORDS.sub(coord, q)

    def ident(m: re.Match[str]) -> str:
        v = m.group(0)
        if len(v) == 9:
            s.mmsi.append(v)
            return " VESSEL "
        if imo_check_digit(v):
            s.imo.append(v)
            return " VESSEL "
        s.invalid_ids.append(v)
        return " VESSEL "

    def labelled(m: re.Match[str]) -> str:
        v = m.group(2)
        if len(v) in (7, 9):
            return m.group(0)
        s.invalid_ids.append(v)
        return f"{m.group(1)} VESSEL "

    q = re.sub(r"(\b(?:MMSI|IMO))\D{0,3}(\d{5,12})(?!\d)", labelled, q, flags=re.I)
    q = re.sub(r"(?<![\d.,])(?:\d{9}|\d{7})(?![\d.,]*\d)", ident, q)
    s.residual = re.sub(r"\s+", " ", q.replace("\x01", " DATE ").replace("\x02", " DATE ")).strip()
    s.numbers = numbers_in(s.residual)
    s.masked = s.residual
    return s
