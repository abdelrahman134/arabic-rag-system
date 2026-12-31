"""Thumbs-down answers -> review list -> verified examples.

``export_rows`` writes what the system understood next to each disliked question. A person
corrects ``meaning`` and sets ``verified`` to true; only those rows are imported. Vessel names
and identifiers are replaced by the invented names of the example bank before anything is
stored, because examples are shown to the LLM for every user.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.language import detect_language
from app.db.models import Feedback, Message
from app.understanding.entities import EntityIndex, norm
from app.understanding.meaning import Meaning
from app.understanding.slots import extract

FILE = Path("understanding") / "verified_examples.jsonl"
#: Invented vessels that stand in for real ones.
STAND_INS = ("PEARL KARIM", "GULF FALCON", "CEDAR TRADER", "AMAL 7", "ZAYTUNA")


def disliked(session: Session, limit: int = 500) -> list[tuple[str, str, str]]:
    """(question, answer, comment) of answers rated down, newest first."""
    rows = session.execute(
        select(Feedback, Message)
        .join(Message, Message.id == Feedback.message_id)
        .where(Feedback.rating == -1)
        .order_by(Feedback.created_at.desc())
        .limit(limit)
    ).all()
    out = []
    for f, m in rows:
        q = session.scalar(
            select(Message.content)
            .where(
                Message.conversation_id == m.conversation_id,
                Message.role == "user",
                Message.created_at <= m.created_at,
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        if q:
            out.append((q, m.content, f.comment))
    return out


def export_rows(items: Iterable[tuple[str, str, str]], understand: Any) -> list[dict[str, Any]]:
    """One review row per different question. ``understand(question)`` -> meaning dict or None."""
    seen: set[str] = set()
    out = []
    for q, answer, comment in items:
        if q in seen:
            continue
        seen.add(q)
        out.append(
            {
                "verified": False,
                "question": q,
                "meaning": understand(q),
                "answer_shown": answer[:600],
                "comment": comment,
            }
        )
    return out


def to_example(row: dict[str, Any], index: EntityIndex) -> dict[str, Any]:
    """Bank entry of one verified row. Raises ``ValueError`` with what is wrong."""
    try:
        m = Meaning.model_validate(row["meaning"]).canonical()
    except (ValidationError, KeyError, TypeError) as exc:
        raise ValueError(f"meaning is not valid: {str(exc).splitlines()[0]}") from exc
    q = str(row["question"])
    names = list(dict.fromkeys([*(x.text for x in index.link(extract(q)).mentions), *m.vessels]))
    if len(names) > len(STAND_INS):
        raise ValueError("more vessels than an example can hold")
    masked = extract(q).masked
    swap = dict(zip(names, STAND_INS, strict=False))
    for real in sorted(swap, key=len, reverse=True):
        if real not in q and norm(real) not in norm(q):
            raise ValueError(f"vessel {real} is not written in the question")
        q = q.replace(real, swap[real])
        masked = masked.replace(real, "VESSEL")
    if any(real in q for real in swap):
        raise ValueError("a vessel name could not be replaced")
    m.vessels = [swap.get(v, v) for v in m.vessels]
    for c in m.filters:
        c.value = swap.get(c.value, c.value)
    s = extract(q)
    if s.mmsi or s.imo or s.records or m.record_id:
        raise ValueError("the question still holds an identifier; write it without the number")
    return {
        "q": q,
        "masked": masked,
        "lang": detect_language(q) or "ar",
        "group": f"verified:{norm(masked)}",
        "numbers": list(index.link(s).numbers),
        "m": m.model_dump(exclude_defaults=True, exclude_none=True),
    }


def import_rows(
    rows: Iterable[dict[str, Any]], index: EntityIndex, target: Path
) -> tuple[int, list[str]]:
    """Append verified rows to ``target``; returns how many and the problems of the others."""
    have = set()
    if target.exists():
        have = {json.loads(x)["masked"] for x in target.read_text(encoding="utf-8").splitlines()}
    new, problems = [], []
    for n, row in enumerate(rows, 1):
        if row.get("verified") is not True:
            continue
        try:
            e = to_example(row, index)
        except ValueError as exc:
            problems.append(f"row {n}: {exc}")
            continue
        if e["masked"] not in have:
            have.add(e["masked"])
            new.append(e)
    if new:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as f:
            f.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in new)
    return len(new), problems


__all__ = ["FILE", "disliked", "export_rows", "import_rows", "to_example"]
