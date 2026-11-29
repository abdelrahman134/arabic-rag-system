"""Language detection in code (not by the LLM), for questions and answers (CLAUDE.md §6).

Decision D-008: the majority is counted over **words**, not letters, with a letter
count as tie-breaker. Letter counting misclassifies typical Arabic questions that
contain English system names, e.g. ``ما موعد إطلاق Project Falcon؟``: 13 Latin letters
outweigh 11 Arabic ones, but the question is clearly Arabic (4 Arabic words vs 2 Latin).
"""

from __future__ import annotations

import re
from typing import Literal

Language = Literal["ar", "en"]

# Arabic letters incl. supplement/extended blocks and presentation forms.
_AR_LETTER = r"ؠ-يٮ-ۓۺ-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿"
_AR_LETTER_RE = re.compile(f"[{_AR_LETTER}]")
_LATIN_LETTER_RE = re.compile(r"[A-Za-zÀ-ɏ]")
_WORD_RE = re.compile(r"\w+", re.UNICODE)
_MIN_LETTERS = 3


def count_scripts(text: str) -> tuple[int, int, int, int]:
    """Return ``(arabic_words, latin_words, arabic_letters, latin_letters)``.

    A word counts for the script that has the majority of its letters; words without
    letters (numbers, codes such as ``2026``) count for neither.
    """
    ar_words = lat_words = 0
    for word in _WORD_RE.findall(text):
        a = len(_AR_LETTER_RE.findall(word))
        latin = len(_LATIN_LETTER_RE.findall(word))
        if a > latin:
            ar_words += 1
        elif latin > a:
            lat_words += 1
    return (
        ar_words,
        lat_words,
        len(_AR_LETTER_RE.findall(text)),
        len(_LATIN_LETTER_RE.findall(text)),
    )


def detect_language(text: str, previous: Language | None = None) -> Language | None:
    """Detect whether ``text`` is Arabic or English.

    Args:
        text: The text to classify.
        previous: Language of the previous message; used when the text has no letters
            (``"2026"``, ``"؟"``) or the counts are exactly tied.

    Returns:
        ``"ar"``, ``"en"``, or ``previous`` (possibly None) when undecidable.
    """
    ar_w, lat_w, ar_l, lat_l = count_scripts(text)
    # Very short replies ("ok", "لا") carry no reliable signal: keep the conversation's
    # language when we know it.
    if previous is not None and ar_l + lat_l < _MIN_LETTERS:
        return previous
    if ar_w != lat_w:
        return "ar" if ar_w > lat_w else "en"
    if ar_l != lat_l:
        return "ar" if ar_l > lat_l else "en"
    return previous
