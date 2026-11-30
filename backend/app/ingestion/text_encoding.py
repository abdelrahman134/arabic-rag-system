"""Encoding detection for text files, with special care for legacy Arabic encodings.

Order: BOM -> strict UTF-8 -> score candidate single-byte Arabic encodings
(Windows-1256, ISO-8859-6) plus charset-normalizer's best guess. Windows-1256 and
ISO-8859-6 map the same bytes to different letters, so candidates are scored by how much
of the decoded text is Arabic letters forming common Arabic words, with a penalty for
accented Latin letters (typical of a wrong Windows-1256 guess) and control characters.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass

from charset_normalizer import from_bytes

_BOMS = [
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
]
_ARABIC_CANDIDATES = ["cp1256", "iso8859_6"]
_COMMON_AR = frozenset(
    [
        "في",
        "من",
        "على",
        "إلى",
        "الى",
        "أن",
        "ان",
        "عن",
        "مع",
        "هذا",
        "هذه",
        "التي",
        "الذي",
        "كان",
        "لا",
        "ما",
        "أو",
        "او",
        "كل",
        "بعد",
        "قبل",
        "بين",
        "حتى",
        "عند",
        "تم",
        "يتم",
        "وفي",
        "ومن",
    ]
)
_AR_LETTER = re.compile("[ء-ي]")
_ACCENTED = re.compile("[À-ÿ]")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_WORD = re.compile(r"\w+")


@dataclass(frozen=True)
class Decoded:
    """Decoded text and how it was decided."""

    text: str
    encoding: str
    method: str  # bom | utf-8 | scored | charset-normalizer | latin-1-fallback
    confidence: float


def _score(text: str) -> float:
    if not text:
        return 0.0
    letters = sum(ch.isalpha() for ch in text) or 1
    ar = len(_AR_LETTER.findall(text)) / letters
    words = _WORD.findall(text)
    common = sum(w in _COMMON_AR for w in words) / max(len(words), 1)
    accented = len(_ACCENTED.findall(text)) / letters
    control = len(_CONTROL.findall(text)) / max(len(text), 1)
    return ar + 2.0 * common - 3.0 * accented - 10.0 * control


def decode_text(data: bytes) -> Decoded:
    """Decode bytes of an unknown text file. Line endings are normalised to ``\\n``."""
    for bom, enc in _BOMS:
        if data.startswith(bom):
            return Decoded(_nl(data[len(bom) :].decode(enc)), enc, "bom", 1.0)
    try:
        return Decoded(_nl(data.decode("utf-8")), "utf-8", "utf-8", 1.0)
    except UnicodeDecodeError:
        pass
    candidates: dict[str, str] = {}
    for enc in _ARABIC_CANDIDATES:
        try:
            candidates[enc] = data.decode(enc)
        except UnicodeDecodeError:
            continue
    best_cn = from_bytes(data).best()
    if best_cn is not None and best_cn.encoding not in candidates:
        with contextlib.suppress(UnicodeDecodeError, LookupError):
            candidates[best_cn.encoding] = data.decode(best_cn.encoding)
    if candidates:
        scored = sorted(((_score(t), e) for e, t in candidates.items()), reverse=True)
        top, enc = scored[0]
        margin = top - (scored[1][0] if len(scored) > 1 else 0.0)
        method = "scored" if enc in _ARABIC_CANDIDATES else "charset-normalizer"
        return Decoded(_nl(candidates[enc]), enc, method, max(0.0, min(1.0, margin)))
    return Decoded(_nl(data.decode("latin-1")), "latin-1", "latin-1-fallback", 0.0)


def looks_like_text(data: bytes, sample: int = 65536) -> bool:
    """Heuristic: decodable with few control characters (used for unknown formats)."""
    head = data[:sample]
    if b"\x00" in head and not head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    text = decode_text(head).text
    if not text:
        return False
    return len(_CONTROL.findall(text)) / len(text) < 0.01


def _nl(text: str) -> str:
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
