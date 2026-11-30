"""Format-agnostic extraction quality checks (CLAUDE.md §5.1 step 5) and Arabic repairs.

Signals per unit text:
  * plausibility    - share of characters that belong to normal Arabic/Latin text
  * letter share    - Arabic/Latin letters among non-space characters
  * presentation    - share of letters that are presentation-form glyphs (U+FB50-U+FEFF)
  * reversed        - share of Arabic words that look reversed (start with ة/ى/a mark;
                      'reversed tanween' words like امويً) - observed with pdfium (D-016)
  * mojibake        - UTF-8 Arabic decoded as Windows-1252 ("Ø§Ù„..."), U+FFFD
  * valid words     - share of word tokens that are single-script and of plausible length
  * density         - characters per page area / image coverage (PDF pages)
The score is 1.0 for clean text and drops multiplicatively with each problem.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.ingestion.plausibility import letter_share, text_plausibility

_AR_WORD = re.compile("[\u0621-\u064a\u064b-\u065f\u0670\u0640]+")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_PRESENTATION = re.compile("[\ufb50-\ufdff\ufe70-\ufefe]")
_MOJIBAKE = re.compile(
    "[\u00d8\u00d9][\u0080-\u00bf\u2018-\u203a\u0152-\u0192]|\u00c3[\u0080-\u00bf]|\ufffd"
)
_MARKS = "\u064b-\u065f\u0670"
_REVERSED_START = re.compile(f"^[\u0629\u0649{_MARKS}\u0640]")
_REVERSED_TANWEEN = re.compile(
    f"^\u0627[\u0621-\u064a{_MARKS}]*[\u0621-\u0626\u0628-\u0628\u062a-\u064a]\u064b$"
)
_CLUSTER = re.compile(f".[{_MARKS}]*", re.DOTALL)
_AR_CHAR = re.compile("[\u0600-\u06ff]")


@dataclass
class Quality:
    """Quality assessment of one candidate text."""

    score: float
    ok: bool
    signals: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def reversed_words(text: str) -> tuple[int, int]:
    """(suspicious reversed Arabic words, Arabic words)."""
    words = _AR_WORD.findall(text)
    bad = sum(1 for w in words if _REVERSED_START.match(w) or _REVERSED_TANWEEN.match(w))
    return bad, len(words)


def assess(
    text: str,
    *,
    min_chars: int = 1,
    min_score: float = 0.75,
    page_area_pt2: float | None = None,
    image_coverage: float | None = None,
    min_chars_per_page: int = 30,
) -> Quality:
    """Score a candidate text for one unit."""
    stripped = "".join(text.split())
    chars = len(stripped)
    reasons: list[str] = []
    if chars < min_chars:
        return Quality(0.0, False, {"chars": chars}, ["no text"])
    plaus = text_plausibility(text)
    letters = letter_share(text)
    letter_count = sum(1 for c in stripped if c.isalpha()) or 1
    pres = len(_PRESENTATION.findall(text)) / letter_count
    bad_rev, ar_words = reversed_words(text)
    rev = bad_rev / ar_words if ar_words else 0.0
    moj = len(_MOJIBAKE.findall(text)) / max(chars, 1)
    words = _WORD.findall(text)
    valid = (
        sum(
            1
            for w in words
            if 1 <= len(w) <= 25 and (bool(_AR_CHAR.search(w)) != bool(re.search("[A-Za-z]", w)))
        )
        / len(words)
        if words
        else 0.0
    )
    score = plaus
    score *= max(0.0, 1 - 2 * pres)
    score *= max(0.0, 1 - 3 * rev)
    score *= max(0.0, 1 - 20 * moj)
    if words:
        score *= 0.5 + 0.5 * valid
    if letters < 0.15:
        score *= 0.8  # mostly numbers/symbols: possible for tables, suspicious for prose
    signals = {
        "chars": chars,
        "plausibility": round(plaus, 3),
        "letter_share": round(letters, 3),
        "presentation_forms": round(pres, 3),
        "reversed_words": round(rev, 3),
        "mojibake": round(moj, 4),
        "valid_words": round(valid, 3),
    }
    if page_area_pt2:
        density = chars / (page_area_pt2 / 1000)
        signals["chars_per_1000pt2"] = round(density, 2)
        if chars < min_chars_per_page:
            score *= 0.5
            reasons.append("very little text on page")
    if image_coverage is not None:
        signals["image_coverage"] = round(image_coverage, 3)
    if pres > 0.05:
        reasons.append("presentation-form glyphs")
    if rev > 0.03:
        reasons.append("reversed Arabic words")
    if moj > 0.002:
        reasons.append("mojibake / replacement characters")
    if plaus < 0.9:
        reasons.append("implausible characters")
    score = round(max(0.0, min(1.0, score)), 4)
    return Quality(score, score >= min_score, signals, reasons)


# ----------------------------------------------------------------------------- repairs
_PERCENT_BEFORE = re.compile(r"(?<![\w%])%(\d[\d.,]*)")
_AR_COMMA_BEFORE_NUM = re.compile(r"\u060c(\d[\d,.]*)")
_CODE_FLIPPED = re.compile(r"(?<![\w-])-((?:\d+-)*\d+)([A-Z]{1,6})(?![\w-])")
# pdfium splits a word ending in tanween-alef ("بدءاً") into lone alef, the reversed stem
# and a lone fathatan: "ا ءدب ً". A lone alef or a lone combining mark is never a word.
_SPLIT_TANWEEN = re.compile("(?<!\\S)\u0627 ([\u0621-\u064a]+) \u064b(?!\\S)")
# A sentence-final full stop placed before the number in RTL lines: "عام .2027".
_PERIOD_BEFORE_NUM = re.compile(r"(?<!\S)\.(\d[\d,]*)(?=[ \t]*$)", re.MULTILINE)
# Brackets pdfium cannot place in RTL runs come out as isolated tokens: ") ( ) ... ( ...".
# Removed only on lines whose bracket sequence is malformed ("( أ ) مع ( ب )" is kept).
_STRAY_BRACKET = re.compile(r"(?<!\S)[()](?!\S)[ \t]*")


def _brackets_well_formed(line: str) -> bool:
    depth = 0
    for ch in line:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _drop_stray_brackets(text: str) -> tuple[str, int]:
    total = 0
    lines = []
    for line in text.split("\n"):
        if not _brackets_well_formed(line):
            line, n = _STRAY_BRACKET.subn("", line)
            total += n
        lines.append(line)
    return "\n".join(lines), total


def _fix_reversed_word(word: str) -> str:
    if not (_REVERSED_TANWEEN.match(word) or _REVERSED_START.match(word)):
        return word
    if _REVERSED_TANWEEN.match(word):
        base = word[:-1]
        clusters = _CLUSTER.findall(base)
        return "".join(reversed(clusters)) + "\u064b"
    clusters = _CLUSTER.findall(word)
    return "".join(reversed(clusters))


def repair_arabic(text: str, *, pdf: bool = True) -> tuple[str, dict[str, int]]:
    """Repair known PDF text-layer defects. Returns (text, counts per repair).

    ``pdf=False`` (Office/text formats) applies only the word-level repairs; the
    bracket/period/split-word rules describe pdfium's RTL layout defects and are never
    applied to text that did not come from a PDF text layer.
    """
    counts = {
        "reversed_words": 0,
        "split_tanween": 0,
        "percent": 0,
        "arabic_comma": 0,
        "codes": 0,
        "period_before_number": 0,
        "stray_brackets": 0,
    }

    def word_sub(m: re.Match[str]) -> str:
        fixed = _fix_reversed_word(m.group(0))
        if fixed != m.group(0):
            counts["reversed_words"] += 1
        return fixed

    if _AR_CHAR.search(text):
        if pdf:
            text, counts["split_tanween"] = _SPLIT_TANWEEN.subn(
                lambda m: "".join(reversed(_CLUSTER.findall(m.group(1)))) + "\u0627\u064b",
                text,
            )
        text = _AR_WORD.sub(word_sub, text)
        text, counts["percent"] = _PERCENT_BEFORE.subn(r"\1%", text)
        text, counts["arabic_comma"] = _AR_COMMA_BEFORE_NUM.subn("\\1\u060c", text)
        text, counts["codes"] = _CODE_FLIPPED.subn(r"\2-\1", text)
        if pdf:
            text, counts["period_before_number"] = _PERIOD_BEFORE_NUM.subn(r"\1.", text)
            text, counts["stray_brackets"] = _drop_stray_brackets(text)
    return text, counts


def repair_payload(
    blocks: list[dict[str, Any]], *, pdf: bool = True
) -> tuple[list[dict[str, Any]], int]:
    """Apply :func:`repair_arabic` to block texts and table cells; returns (blocks, changes)."""
    total = 0
    out = []
    for b in blocks:
        b = dict(b)
        if b.get("text"):
            b["text"], c = repair_arabic(b["text"], pdf=pdf)
            total += sum(c.values())
        if b.get("rows"):
            new_rows = []
            for row in b["rows"]:
                new_row = []
                for cell in row:
                    fixed, c = repair_arabic(cell, pdf=pdf)
                    total += sum(c.values())
                    new_row.append(fixed)
                new_rows.append(new_row)
            b["rows"] = new_rows
        out.append(b)
    return out, total
