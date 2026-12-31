"""Language detection in code (not by the LLM), for questions and answers (CLAUDE.md §6).

Decision D-008: the majority is counted over **words**, not letters; grammatical function
words (question words, prepositions, auxiliaries) count extra because borrowed names and
codes are rarely function words; the letter count breaks remaining ties. Letter counting
misclassifies typical Arabic questions that contain English system names, e.g.
``ما موعد إطلاق Project Falcon؟``: 13 Latin letters outweigh 11 Arabic ones, but the
question is clearly Arabic (4 Arabic words vs 2 Latin).
"""

from __future__ import annotations

import re
from typing import Literal

Language = Literal["ar", "en"]

# Arabic letters incl. supplement/extended blocks and presentation forms.
_AR_LETTER = (
    "\u0620-\u064a\u066e-\u06d3\u06fa-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff"
)
_AR_LETTER_RE = re.compile(f"[{_AR_LETTER}]")
_LATIN_LETTER_RE = re.compile(r"[A-Za-zÀ-ɏ]")
_WORD_RE = re.compile(r"\w+", re.UNICODE)
# Grammatical "frame" words. Names, codes and acronyms are usually borrowed from the other
# language, but question words, prepositions and auxiliaries are not, so these carry extra
# weight (D-008, revised after Phase 1 review tests).
_AR_FUNCTION = frozenset(
    [
        "ما",
        "ماذا",
        "من",
        "متى",
        "كم",
        "هل",
        "أين",
        "اين",
        "كيف",
        "لماذا",
        "لم",
        "لن",
        "أي",
        "اي",
        "في",
        "على",
        "عن",
        "إلى",
        "الى",
        "مع",
        "هو",
        "هي",
        "التي",
        "الذي",
        "هذا",
        "هذه",
        "ذلك",
        "تلك",
        "و",
        "أو",
        "او",
        "ثم",
        "بين",
        "حسب",
        "بعد",
        "قبل",
        "عند",
    ]
)
_EN_FUNCTION = frozenset(
    [
        "what",
        "who",
        "whom",
        "whose",
        "when",
        "where",
        "why",
        "how",
        "which",
        "is",
        "are",
        "was",
        "were",
        "do",
        "does",
        "did",
        "can",
        "could",
        "should",
        "will",
        "would",
        "the",
        "a",
        "an",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "from",
        "with",
        "by",
        "about",
        "and",
        "or",
        "please",
    ]
)
_FUNCTION_WEIGHT = 2
_MIN_LETTERS = 3


def _function_hits(text: str) -> tuple[int, int]:
    words = [w.lower() for w in _WORD_RE.findall(text)]
    return sum(w in _AR_FUNCTION for w in words), sum(w in _EN_FUNCTION for w in words)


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
    ar_f, en_f = _function_hits(text)
    ar_score = ar_w + _FUNCTION_WEIGHT * ar_f
    en_score = lat_w + _FUNCTION_WEIGHT * en_f
    if ar_score != en_score:
        return "ar" if ar_score > en_score else "en"
    if ar_l != lat_l:
        return "ar" if ar_l > lat_l else "en"
    return previous


def question_language(text: str, previous: Language | None = None) -> Language | None:
    """Language a *question* is asked in, when it may hold long names of the other language.

    The sentence belongs to the language of its first grammatical word (question word,
    preposition, auxiliary), however long a quoted title is. Without one, codes and ship
    names in capitals are left out of the word count.
    """
    if previous is not None and len(_LATIN_LETTER_RE.findall(text)) + len(
        _AR_LETTER_RE.findall(text)
    ) < _MIN_LETTERS:
        return previous
    for w in _WORD_RE.findall(text):
        if w in _AR_FUNCTION:
            return "ar"
        if w.lower() in _EN_FUNCTION and not (w.isupper() and len(w) > 1):
            return "en"
    if _AR_LETTER_RE.search(text):
        plain = _WORD_RE.sub(lambda m: " " if m[0].isupper() else m[0], text)
        return detect_language(plain, previous) or detect_language(text, previous)
    return detect_language(text, previous)
