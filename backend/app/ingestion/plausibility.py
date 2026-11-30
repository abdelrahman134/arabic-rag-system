"""Cheap 'is this real text?' measure, shared by the unknown-format path and quality scoring."""

from __future__ import annotations

import re
import unicodedata

_ALLOWED = re.compile(
    r"[\w\s"
    r"\u0600-ۿݐ-ݿﭐ-﷿ﹰ-\ufeff"  # Arabic incl. presentation forms
    r".,;:!?%()\[\]{}\"'/\\\-–—_+=*&#@<>|~`^$€£¥"
    r"،؛؟٪٫٬·•…«»“”‘’]"
)


def text_plausibility(text: str) -> float:
    """Share of characters that belong to normal Arabic/Latin text (1.0 = all plausible).

    Control characters, private-use code points, replacement characters (U+FFFD) and stray
    symbol soup from decoding binary data lower the score.
    """
    if not text:
        return 0.0
    good = 0
    for ch in text:
        if ch == "�":
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Co", "Cn", "Cs") and ch not in "\n\t\r":
            continue
        if _ALLOWED.match(ch) and (ch.isascii() or "\u0600" <= ch <= "\ufeff" or ch.isspace()):
            good += 1
    return good / len(text)


def letter_share(text: str) -> float:
    """Share of non-space characters that are Arabic or Latin letters."""
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    letters = sum(
        1
        for c in chars
        if c.isalpha() and (c.isascii() or "\u0600" <= c <= "ۿ" or "ﭐ" <= c <= "\ufeff")
    )
    return letters / len(chars)
