"""Which documents a question is about: titles the user may read, and one short model call.

The model only chooses among numbered titles. The titles come from the database with the roles
inside the query, so a document the user may not see is never offered, named or searched.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import null, select
from sqlalchemy.orm import Session

from app.core.arabic import normalize_arabic
from app.core.corpus import MAIN, SSB, corpus_of
from app.db.models import Document, DocumentRole, DocumentVersion, VersionStatus

#: Titles shown to the model.
MAX_TITLES = 16
#: Titles compared by meaning: the best by spelling, and all the search found.
MAX_COMPARED = 300


@dataclass(frozen=True)
class Title:
    """One readable document of the library (latest version)."""

    document_id: str
    version_id: str
    title: str
    file_name: str
    file_type: str
    added: date
    in_review: bool = False
    units: int | None = None
    summary: str = ""
    keywords: str = ""

    def line(self) -> str:
        """Title and file name, as shown to a model."""
        stem = self.file_name.rsplit(".", 1)[0]
        same = normalize_arabic(stem.replace("_", " ")) == normalize_arabic(self.title)
        return self.title if same else f"{self.title} ({self.file_name})"


@dataclass
class Side:
    """One side of a comparison."""

    about: str
    title: Title | None = None


@dataclass
class Plan:
    """What the question needs from the documents."""

    task: str = "fact"
    named: list[Title] = field(default_factory=list)
    whole: bool = False
    sides: list[Side] = field(default_factory=list)
    rule: str = ""  # asked of the documents first, when the tracked ships are measured by it
    ships: str = ""
    counts: bool = False  # "how many ... are in the table"


def library(session: Session, roles: Sequence[int], details: bool = False) -> list[Title]:
    """Every ordinary document these roles may read (never the ship records).

    ``details`` adds the stored summary and keywords.
    """
    if not roles:
        return []
    rows = session.execute(
        select(
            Document.id, Document.document_key, Document.title, Document.created_at,
            DocumentVersion.id.label("version"), DocumentVersion.file_name,
            DocumentVersion.file_type, DocumentVersion.status, DocumentVersion.unit_count,
            DocumentVersion.enrichment if details else null().label("enrichment"),
        )
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .join(DocumentRole, DocumentRole.document_id == Document.id)
        .where(
            DocumentVersion.is_latest.is_(True),
            DocumentVersion.status.in_([VersionStatus.READY, VersionStatus.NEEDS_REVIEW]),
            Document.deleted_at.is_(None),
            Document.document_key.not_like(f"{SSB}:%"),
            DocumentRole.role_id.in_(list(roles)),
        )
        .order_by(Document.title, Document.id)
    ).all()
    out: dict[str, Title] = {}
    for r in rows:
        if corpus_of(r.document_key) != MAIN:
            continue
        e = r.enrichment or {}
        words = e.get("keywords") or ""
        out[str(r.id)] = Title(
            str(r.id), str(r.version), r.title, r.file_name, r.file_type, r.created_at.date(),
            r.status is VersionStatus.NEEDS_REVIEW, r.unit_count, str(e.get("summary") or ""),
            ", ".join(map(str, words)) if isinstance(words, list) else str(words),
        )  # fmt: skip
    return list(out.values())


def _grams(text: str) -> set[str]:
    out: set[str] = set()
    for w in re.findall(r"\w+", normalize_arabic(text)):
        w = f" {w} "
        out |= {w[i : i + 3] for i in range(len(w) - 2)}
    return out


def nearest_titles(
    question: str,
    titles: list[Title],
    embed: Callable[[list[str]], list[list[float]]] | None,
    found: Sequence[str] = (),
    limit: int = MAX_TITLES,
) -> list[Title]:
    """The titles that could be meant: near in meaning, near in spelling, or found by search."""
    if len(titles) <= limit:
        return titles
    return by_nearness(question, titles, embed, found)[:limit]


def by_nearness(
    question: str,
    titles: list[Title],
    embed: Callable[[list[str]], list[list[float]]] | None,
    found: Sequence[str] = (),
) -> list[Title]:
    """All titles, the one most likely meant first."""
    asked = _grams(question)
    spelled = {
        t.document_id: len(asked & g) / (len(g) or 1)
        for t in titles
        for g in [_grams(t.title) or _grams(t.file_name)]
    }
    if len(titles) > MAX_COMPARED:
        first = sorted(titles, key=lambda t: -spelled[t.document_id])[:MAX_COMPARED]
        titles = [t for t in titles if t.document_id in set(found)] + first
        titles = list({t.document_id: t for t in titles}.values())
        spelled = {t.document_id: spelled[t.document_id] for t in titles}
    near = dict.fromkeys(spelled, 0.0)
    if embed is not None:
        q, *rest = embed([question, *(t.line() for t in titles)])
        for t, v in zip(titles, rest, strict=True):
            near[t.document_id] = sum(a * b for a, b in zip(q, v, strict=True))
    ranks: dict[str, float] = dict.fromkeys(spelled, 0.0)
    searched = {d: float(-i) for i, d in enumerate(dict.fromkeys(found))}
    for scores in (near, spelled, searched):
        for i, d in enumerate(sorted(scores, key=lambda d: -scores[d])):
            if d in ranks:
                ranks[d] += 1 / (3 + i)
    return sorted(titles, key=lambda t: -ranks[t.document_id])


def read_plan(raw: str | None, titles: list[Title]) -> Plan | None:
    """The reply as a plan; None when it cannot be used."""
    try:
        d = json.loads(raw or "")
        task = str(d["task"])
    except (ValueError, KeyError, TypeError):
        return None

    def at(n: Any) -> Title | None:
        return titles[n - 1] if isinstance(n, int) and 1 <= n <= len(titles) else None

    named = list(dict.fromkeys(t for n in d.get("named") or [] if (t := at(n))))
    sides = [
        Side(str(x["about"]).strip(), at(x.get("document")))
        for x in d.get("sides") or []
        if isinstance(x, dict) and str(x.get("about") or "").strip()
    ]
    if task != "compare" or len(sides) < 2:
        sides = []
    rule, ships = (str(d.get(k) or "").strip() for k in ("rule", "ships"))
    if ships and not rule and sides:  # read as two sides: the rule and the ships
        rule = sides[0].about
    if not rule or not ships:
        rule = ships = ""
    return Plan(task, named, bool(d.get("whole")), sides, rule, ships, bool(d.get("counts")))


_YEAR = re.compile(r"(?<!\d)(?:1[89]|2[01])\d\d(?!\d)")


def newest(titles: list[Title], effective: dict[str, str], today: date) -> Title | None:
    """The latest of them that is already in force; None when their dates do not tell.

    The date is the stored effective date, or the last year in the title or file name.
    """
    dated: list[tuple[str, Title]] = []
    for x in titles:
        years = _YEAR.findall(x.title) or _YEAR.findall(x.file_name)
        when = effective.get(x.document_id) or max(years, default="")
        if not when:
            return None
        if when <= (today.isoformat() if len(when) > 4 else str(today.year)):
            dated.append((when, x))
    dated.sort(key=lambda d: d[0], reverse=True)
    if not dated or (len(dated) > 1 and dated[0][0][:4] == dated[1][0][:4]
                     and min(len(d[0]) for d in dated[:2]) == 4):  # fmt: skip
        return None  # two of the same year
    return None if len(dated) > 1 and dated[0][0] == dated[1][0] else dated[0][1]


#: File types of the library, by the word people use.
TYPES = {
    "pdf": {"pdf"},
    "word": {"docx", "doc", "rtf", "odt"},
    "excel": {"xlsx", "xls", "xlsm", "ods"},
    "powerpoint": {"pptx", "ppt", "odp"},
    "image": {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp"},
    "text": {"csv", "tsv", "txt", "md", "html", "htm", "json", "yaml", "yml", "xml", "log"},
}


def period(added: str, start: str, end: str, today: date) -> tuple[date | None, date | None]:
    """First and last day (both included) of when files were added."""
    month = today.replace(day=1)
    if added == "today":
        return today, today
    if added == "this_week":
        return today - timedelta(days=6), today
    if added == "this_month":
        return month, today
    if added == "last_month":
        last = month - timedelta(days=1)
        return last.replace(day=1), last
    if added == "this_year":
        return today.replace(month=1, day=1), today
    if added == "dates":

        def day(text: str) -> date | None:
            try:
                return date.fromisoformat(text)
            except ValueError:
                return None

        return day(start), day(end)
    return None, None
