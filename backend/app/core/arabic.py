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
