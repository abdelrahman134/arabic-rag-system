"""Arabic text normalisation for keyword/sparse search ONLY (CLAUDE.md §6).

Original text is kept for display and for the LLM. The same function must be applied to
indexed text and to queries:
  أ إ آ ٱ -> ا ; ى -> ي ; ة -> ه ; remove tashkeel ; remove tatweel ;
  Arabic-Indic and Persian digits -> Western digits.
"""

from __future__ import annotations

import re
import unicodedata

_TASHKEEL = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭ]")
_TATWEEL = "ـ"
_TRANS = str.maketrans(
    {
        "أ": "ا",  # أ
        "إ": "ا",  # إ
        "آ": "ا",  # آ
        "ٱ": "ا",  # ٱ
        "ى": "ي",  # ى -> ي
        "ة": "ه",  # ة -> ه
        **{chr(0x0660 + i): str(i) for i in range(10)},  # ٠-٩
        **{chr(0x06F0 + i): str(i) for i in range(10)},  # ۰-۹
    }
)
_WS = re.compile(r"\s+")


def normalize_arabic(text: str) -> str:
    """Search-normalised form of ``text`` (Latin text is lower-cased, otherwise unchanged).

    NFKC first maps presentation-form glyphs (U+FB50-U+FEFF) to base letters, so text from
    legacy PDFs still matches.
    """
    text = unicodedata.normalize("NFKC", text)
    text = _TASHKEEL.sub("", text).replace(_TATWEEL, "")
    return _WS.sub(" ", text.translate(_TRANS)).strip().lower()


_TOKEN = re.compile(r"[0-9]+|[a-z]+|[ء-ي]+")


def search_tokens(text: str) -> list[str]:
    """Script-homogeneous tokens of normalised text."""
    return _TOKEN.findall(normalize_arabic(text))


_HAMZA = str.maketrans({"ؤ": "و", "ئ": "ي", "ء": None})
_ARABIC_WORD = re.compile(r"[ء-ي]+")
_ARTICLE = ("وال", "فال", "بال", "كال", "لل", "ال")
_CLITIC = ("و", "ف", "ب", "ك", "ل")
_SUFFIX = ("هما", "ها", "هم", "ات", "ان", "ون", "ين", "تها", "ته", "يه", "ه", "ي", "ا")
_MIN_STEM = 3


def light_stem(token: str) -> str:
    """Light stem of a normalised Arabic token: clitics, article and common endings removed.

    Only an additional search signal (Phase 33): a wrong cut costs a little ranking noise,
    never an exact match, because the unstemmed token is always searched as well.
    """
    if not _ARABIC_WORD.fullmatch(token):
        return token
    t = token.translate(_HAMZA)
    for p in _ARTICLE:
        if t.startswith(p) and len(t) - len(p) >= _MIN_STEM:
            t = t[len(p) :]
            break
    else:
        # one-letter clitics are often part of the root, so they need a longer rest
        if t.startswith(_CLITIC) and len(t) - 1 > _MIN_STEM:
            t = t[1:]
    for _ in range(2):
        for s in _SUFFIX:
            if t.endswith(s) and len(t) - len(s) >= _MIN_STEM:
                t = t[: -len(s)]
                break
        else:
            break
    return t
