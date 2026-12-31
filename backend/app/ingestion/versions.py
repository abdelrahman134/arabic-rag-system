"""Document versions: from when a version applies, and which version replaced it."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from app.core.arabic import normalize_arabic


def checked_effective_date(reply: str | None, text: str) -> str | None:
    """The date of a model reply, only when the quoted words are really in the document."""
    try:
        got = json.loads(reply or "{}")
        day = date.fromisoformat(str(got["effective_date"]))
        quote = str(got["quote"])
    except (KeyError, TypeError, ValueError):
        return None

    def flat(t: str) -> str:
        return " ".join(normalize_arabic(t).split())

    stated = {int(n) for n in re.findall(r"\d+", flat(quote))}
    if len(flat(quote)) < 6 or flat(quote) not in flat(text) or not {day.year, day.day} <= stated:
        return None
    return day.isoformat()


def version_note(
    lang: str, no: int, effective: str | None, newer: int | None, newer_from: str | None
) -> str:
    """One line that tells which version a passage comes from."""
    if lang == "ar":
        out = f"الإصدار {no}" + (f"، يسري من {effective}" if effective else "")
        if newer:
            out += f"، حلّ محله الإصدار {newer}" + (f" من {newer_from}" if newer_from else "")
        return out
    out = f"version {no}" + (f", in effect from {effective}" if effective else "")
    if newer:
        out += f", replaced by version {newer}" + (f" from {newer_from}" if newer_from else "")
    return out


def effect_note(lang: str, effective: str) -> str:
    """The date of a document that has only one version."""
    return f"يسري من {effective}" if lang == "ar" else f"in effect from {effective}"


def mark_superseded(old: Any, new: Any) -> None:
    """Remember on the old version which version replaced it (JSON column, no schema change)."""
    old.enrichment = {
        **(old.enrichment or {}),
        "superseded_by": {
            "version_id": str(new.id),
            "version_no": new.version_no,
            "effective_date": (new.enrichment or {}).get("effective_date"),
        },
    }
