"""Checks of a translated query in code: nothing exact may get lost, and a poor translation
must not steer the search."""

from __future__ import annotations

import re

from app.core.arabic import light_stem, search_tokens
from app.core.language import detect_language

#: Codes, numbers and names in Latin letters: the same in both languages.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
_NUMBER = re.compile(r"\d+(?:[.,/:-]\d+)*")
_LATIN = re.compile(r"[A-Za-z][\w.-]*[A-Za-z0-9]")


def exact_terms(text: str, *, latin: bool) -> list[str]:
    """Numbers of the query, plus its Latin words when the query is Arabic."""
    t = text.translate(_DIGITS)
    found = _NUMBER.findall(t) + (_LATIN.findall(t) if latin else [])
    return list(dict.fromkeys(found))


def _form(text: str) -> str:
    """Normalised words without Arabic prefixes, for a whole-word comparison."""
    return " " + " ".join(light_stem(t) for t in search_tokens(text)) + " "


def check_translation(
    query: str, translation: str, target: str, glossary: dict[str, str]
) -> tuple[str | None, list[str]]:
    """(usable translation or None, notes). Lost exact terms and glossary terms are added."""
    if detect_language(translation) not in (target, None):
        return None, ["weak translation ignored: not in the other language"]
    if len(translation) > 6 * len(query) + 60:
        return None, ["weak translation ignored: it is not a translation of the question"]
    notes: list[str] = []
    out = translation
    low = out.translate(_DIGITS).lower()
    lost = [t for t in exact_terms(query, latin=target == "en") if t.lower() not in low]
    if lost:
        out += " " + " ".join(lost)
        notes.append("weak translation: added " + ", ".join(lost))
    asked, have = _form(query), _form(out)
    for a, b in glossary.items():
        for term, other in ((a, b), (b, a)):
            if _form(term) in asked and _form(other) not in have:
                out += f" {other}"
                notes.append(f"glossary: {term} = {other}")
    return out, notes
