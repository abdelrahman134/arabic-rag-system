"""Text-accuracy metrics shared by the OCR benchmark and the extraction report."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

from rapidfuzz.distance import Levenshtein

from app.core.arabic import normalize_arabic

_BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\u061c]")
_MD = re.compile(r"(^#{1,6}\s+|\*\*|__|^\s*[-*]\s+|^>\s*|\[\^\]\s*)", re.MULTILINE)
_TABLE_RULE = re.compile(r"^\|?(\s*:?-{3,}:?\s*\|)+\s*$", re.MULTILINE)
_WS = re.compile(r"\s+")
_PUNCT_SPACE = re.compile(r"\s*([|])\s*")


def strict_form(text: str) -> str:
    """NFC, no bidi marks / Markdown syntax / table rules, all whitespace collapsed.

    Characters, diacritics, digits and punctuation are kept: this is the CER a reader sees.
    """
    text = unicodedata.normalize("NFC", _BIDI.sub("", text))
    text = _TABLE_RULE.sub(" ", text)
    text = _MD.sub("", text).replace("|", " ")
    return _WS.sub(" ", text).strip()


def search_form(text: str) -> str:
    """§6 search normalisation (what keyword search sees) on top of :func:`strict_form`."""
    return normalize_arabic(strict_form(text))


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate = edit distance / reference length (can exceed 1.0)."""
    if not reference:
        return 0.0 if not hypothesis else 1.0
    return Levenshtein.distance(reference, hypothesis) / len(reference)


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate over whitespace tokens."""
    ref, hyp = reference.split(), hypothesis.split()
    if not ref:
        return 0.0 if not hyp else 1.0
    return Levenshtein.distance(ref, hyp) / len(ref)


def word_recall(reference: str, hypothesis: str) -> float:
    """Order-insensitive share of reference words present in the hypothesis (multiset)."""
    ref, hyp = Counter(reference.split()), Counter(hypothesis.split())
    total = sum(ref.values())
    return sum(min(n, hyp[w]) for w, n in ref.items()) / total if total else 1.0


def word_precision(reference: str, hypothesis: str) -> float:
    """Share of hypothesis words that occur in the reference (multiset): misreads and
    hallucinations lower it. Used for OCR of one image inside a larger unit, where the
    unit truth is a superset of the image text and CER is not meaningful."""
    return word_recall(hypothesis, reference)


def scores(reference: str, hypothesis: str) -> dict[str, float]:
    """All metrics on strict and search-normalised forms."""
    rs, hs = strict_form(reference), strict_form(hypothesis)
    rn, hn = search_form(reference), search_form(hypothesis)
    return {
        "cer": round(cer(rs, hs), 4),
        "wer": round(wer(rs, hs), 4),
        "cer_norm": round(cer(rn, hn), 4),
        "wer_norm": round(wer(rn, hn), 4),
        "word_recall_norm": round(word_recall(rn, hn), 4),
        "word_precision_norm": round(word_precision(rn, hn), 4),
        "ref_chars": len(rs),
    }
