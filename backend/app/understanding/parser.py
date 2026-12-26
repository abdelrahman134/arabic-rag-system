"""question (+ previous meaning) -> checked Meaning.

1. exact things are extracted in code (ids, dates, numbers) and vessel names are linked;
2. a question whose masked wording equals a verified example takes that example's meaning;
3. otherwise the LLM fills the schema, shown the nearest verified examples;
4. the result is checked against what is written in the question. One repair attempt with
   the concrete problem; if a constraint is still unaccounted for, the user is asked.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.generation.prompts import PromptTemplate, load_prompt
from app.understanding.entities import EntityIndex, Identity, Linked, norm
from app.understanding.examples import Example, ExampleIndex, diverse
from app.understanding.layer import COUNTRIES, DATASETS
from app.understanding.meaning import Condition, Meaning, json_schema
from app.understanding.register import REGISTER
from app.understanding.relations import RELATION_FIELDS
from app.understanding.slots import DIGITS, Slots, extract

logger = logging.getLogger(__name__)
#: (prompt, values) -> completion text or None when the LLM is unavailable
Complete = Callable[[PromptTemplate, dict[str, str]], str | None]
EXAMPLES_SHOWN = 4
#: Without an LLM, a neighbour this close (and its runner-up agreeing) is accepted.
FALLBACK_SIMILARITY = 0.93


@dataclass
class Parsed:
    """The checked meaning and how it was obtained."""

    meaning: Meaning | None
    source: str  # example | llm | llm_repaired | neighbour | none
    slots: Slots
    linked: Linked
    known: dict[str, list[Identity]] = field(default_factory=dict)
    #: things written in the question that the meaning does not account for
    unmet: list[str] = field(default_factory=list)
    error: str | None = None
    #: domain of the most similar verified example, for when nothing could be parsed
    nearest_domain: str | None = None


def prompt() -> PromptTemplate:
    """Parser prompt with its schema; the schema is part of the cache key."""
    p = load_prompt("understanding", "parse")
    schema = json_schema()
    tag = hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()[:8]
    return p.model_copy(update={"json_schema": schema, "version": f"{p.version}-{tag}"})


def _static_values() -> dict[str, str]:
    datasets = "\n  ".join(f"- {d.name}: {d.description}" for d in DATASETS.values())
    lines = []
    for d in DATASETS.values():
        names = []
        for n, f in d.fields.items():
            codes = f" ({'|'.join(f.values)})" if f.values and f.type == "text" else ""
            names.append(n + codes)
        lines.append(f"- {d.name}: {', '.join(names)}")
    return {"datasets": datasets, "fields": "\n  ".join(lines)}


STATIC = _static_values()


def compact(m: Meaning | dict[str, Any]) -> str:
    """Meaning as the short JSON the prompt shows."""
    d = m.model_dump(exclude_defaults=True, exclude_none=True) if isinstance(m, Meaning) else m
    d = {k: v for k, v in d.items() if k not in ("compare", "confidence")}
    if d.get("domain") == "documents" and "task" not in d:
        d["task"] = "fact"
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


class Parser:
    """Stateless; one instance per process."""

    def __init__(self, examples: ExampleIndex, complete: Complete) -> None:
        self.examples, self.complete = examples, complete
        self.prompt = prompt()

    def parse(
        self,
        question: str,
        index: EntityIndex,
        previous: Meaning | None = None,
        *,
        skip: str | None = None,
    ) -> Parsed:
        """``skip`` leaves one example group out (evaluation on the development split)."""
        slots = extract(question)
        linked = index.link(slots)
        out = Parsed(None, "none", slots, linked)
        same = self.examples.same_wording(linked.masked, skip) if previous is None else None
        if same is not None:
            m = fill(same, slots, linked)
            if m is not None:
                return self._checked(out, m, "example", index, None)
        hits = self.examples.nearest(linked.masked, 24, skip=skip)
        out.nearest_domain = hits[0][1].meaning.get("domain", "vessel_data") if hits else None
        shown = diverse(hits, EXAMPLES_SHOWN)
        values = STATIC | {
            "examples": "\n  ".join(
                f"Q: {e.question}\n  JSON: {compact(e.meaning)}" for e in shown
            ),
            "context": _context(previous),
            "question": question.strip(),
        }
        raw = self.complete(self.prompt, values)
        if raw is None:
            return self._neighbour(out, hits, index, previous)
        m, error = _load(raw)
        if m is not None:
            out = self._checked(out, m, "llm", index, previous)
            if not out.unmet:
                return out
            error = "; ".join(out.unmet)
        fix = values | {
            "context": values["context"] + f"Your previous JSON was {raw.strip()[:400]}\n  "
            f"Problem: {error}. Correct it.\n  "
        }
        raw2 = self.complete(self.prompt, fix)
        m2, error2 = _load(raw2) if raw2 is not None else (None, "unavailable")
        if m2 is not None:
            again = self._checked(
                Parsed(None, "none", slots, linked), m2, "llm_repaired", index, previous
            )
            if out.meaning is None or len(again.unmet) <= len(out.unmet):
                return again
        out.error = error2 if out.meaning is None else None
        return out

    def _neighbour(
        self,
        out: Parsed,
        hits: list[tuple[float, Example]],
        index: EntityIndex,
        previous: Meaning | None,
    ) -> Parsed:
        out.error = "llm_unavailable"
        if previous is not None or len(hits) < 2 or hits[0][0] < FALLBACK_SIMILARITY:
            return out
        if hits[0][1].group != hits[1][1].group:
            return out
        m = fill(hits[0][1], out.slots, out.linked)
        return self._checked(out, m, "neighbour", index, None) if m is not None else out

    def _checked(
        self, out: Parsed, m: Meaning, source: str, index: EntityIndex, previous: Meaning | None
    ) -> Parsed:
        out.source = source
        out.meaning, out.known, out.unmet = check(m, out.slots, out.linked, index, previous)
        return out


# ---------------------------------------------------------------------- helpers
def _load(raw: str) -> tuple[Meaning | None, str]:
    a, b = raw.find("{"), raw.rfind("}")
    if a < 0 or b <= a:
        return None, "not JSON"
    try:
        return Meaning.model_validate(json.loads(raw[a : b + 1])).canonical(), ""
    except json.JSONDecodeError:
        return None, "not valid JSON"
    except ValidationError as exc:
        e = exc.errors()[0]
        return None, f"{'.'.join(map(str, e['loc']))}: {e['msg']}"


def _context(previous: Meaning | None) -> str:
    if previous is None:
        return ""
    return (
        f"Meaning of the previous question: {compact(previous)}\n  "
        'If the new question depends on it (a pronoun, "and ...?", "what about ...?", '
        '"وماذا عن"), return the previous JSON with only the asked part changed. If it stands '
        "on its own, ignore the previous JSON.\n  "
    )


def fill(e: Example, slots: Slots, linked: Linked) -> Meaning | None:
    """The example's meaning with this question's vessels, dates, numbers and record id.

    None when the two questions do not carry the same kinds of things.
    """
    d = json.loads(json.dumps(e.meaning))
    if d.get("domain") != "vessel_data":
        return Meaning.model_validate(d).canonical()
    theirs = extract(e.question)
    names = list(dict.fromkeys(m.text for m in linked.mentions))
    if len(names) != len(d.get("vessels", [])) or len(slots.records) != len(theirs.records):
        return None
    if len(slots.coords) != len(theirs.coords):
        return None
    if len(slots.dates) != len(theirs.dates) or slots.bare_months:
        return None
    if names:
        d["vessels"] = names
    if slots.records:
        d["record_id"] = slots.records[0]
    if slots.period:
        d["date_from"], d["date_to"] = slots.period
    ours, old = linked.numbers, e.numbers
    if len(ours) != len(old):
        return None
    for a, b in zip(old, ours, strict=True):
        if a == b:
            continue
        hit = False
        for f in d.get("filters", []):
            if _same_number(f["value"], a):
                f["value"], hit = f"{b:g}", True
        for k in ("limit", "last_days", "page"):
            if d.get(k) == a:
                d[k], hit = int(b), True
        if not hit:
            return None
    return Meaning.model_validate(d).canonical()


def _same_number(text: str, n: float) -> bool:
    try:
        return abs(float(text) - n) < 1e-9
    except ValueError:
        return False


def check(
    m: Meaning, slots: Slots, linked: Linked, index: EntityIndex, previous: Meaning | None
) -> tuple[Meaning, dict[str, list[Identity]], list[str]]:
    """Make the meaning agree with what is literally in the question.

    Exact things (ids, dates, record ids, linked names) are taken from the text, not from the
    LLM. What still cannot be accounted for is returned.
    """
    m = m.model_copy(deep=True)
    unmet: list[str] = []
    if m.domain != "vessel_data":
        return m, {}, []
    known: dict[str, list[Identity]] = {}
    if previous and previous.vessels and not m.vessels and not linked.mentions:
        # "And December?": only the date changed, so it is still about the same vessel.
        dates: dict[str, Any] = dict.fromkeys(("date_from", "date_to", "last_days"))
        dates["vessels"] = []
        if m.model_copy(update=dates) == previous.model_copy(update=dates) and (
            m.date_from,
            m.date_to,
        ) != (previous.date_from, previous.date_to):
            m.vessels = list(previous.vessels)
    earlier = {norm(v) for v in (previous.vessels if previous else [])}
    if slots.records:
        m.record_id = slots.records[0]
        m = m.canonical()
    elif m.record_id and not (previous and previous.record_id == m.record_id):
        m.record_id = None

    # ---- vessels
    vessels: list[str] = []
    used: set[int] = set()
    # {"field": "mmsi", "value": "<name>"} names the vessel; it is not a constraint of its own
    named = [
        c.value
        for c in m.filters
        if c.field in ("mmsi", "imo", "name")
        and c.op == "="
        and any(norm(x.text) == norm(c.value) for x in linked.mentions)
    ]
    for v in dict.fromkeys([*m.vessels, *named]):
        ids = {_key(i) for i in index.by_id.get(v, []) or index.name_matches(v)}
        hit = next(
            (
                k
                for k, x in enumerate(linked.mentions)
                if k not in used and (norm(x.text) == norm(v) or ids & {_key(i) for i in x.matches})
            ),
            None,
        )
        if hit is not None:
            used.add(hit)
            vessels.append(linked.mentions[hit].text)
        elif norm(v) in earlier:
            vessels.append(v)
        elif _written(v, slots):
            vessels.append(v)  # named in the question but not stored: reported as unknown
    for k, x in enumerate(linked.mentions):
        if k in used:
            continue
        in_filter = any(
            norm(c.value) == norm(x.text)
            or {_key(i) for i in x.matches} & {_key(i) for i in index.name_matches(c.value)}
            for c in m.filters
        )
        # an approximate spelling is only added when the meaning names no vessel at all
        if not in_filter and (x.how in ("id", "exact", "unknown") or not vessels):
            vessels.append(x.text)
    m.vessels = list(dict.fromkeys(vessels))
    if m.vessels and m.missing_info == "vessel":
        m.missing_info = None
    for x in linked.mentions:
        if x.matches:
            known[x.text] = x.matches

    # ---- filters that repeat a vessel, a date or the table's own subject
    m.filters = [
        c
        for c in m.filters
        if not (c.field in ("mmsi", "imo", "name", "ship") and _repeats(c.value, m.vessels, index))
        and not (c.field == "id" and slots.records)
        and not (c.field in ("time", "last_seen", "first_seen") and slots.dates)
    ]

    # ---- time
    inherited = previous and (m.date_from, m.date_to) == (previous.date_from, previous.date_to)
    if slots.period:
        a, b = slots.period
        if len(slots.dates) == 1 and a == b and bool(m.date_from) != bool(m.date_to):
            m.date_from, m.date_to = (a, None) if m.date_from else (None, b)
        else:
            m.date_from, m.date_to = a, b
        m.last_days = None
    elif (m.date_from or m.date_to) and not inherited and not slots.bare_months:
        unmet.append("the question contains no date, but the JSON has one")
        m.date_from = m.date_to = None
    if m.last_days:
        m.date_from = m.date_to = None

    # ---- place
    if slots.coords:
        m.area = [v for pair in slots.coords[:2] for v in pair]
        if m.metric != "in_area":
            unmet.append("the coordinates are not used (metric in_area)")
    elif not (previous and previous.metric == m.metric == "in_area" and m.area == previous.area):
        m.area = []

    # ---- places, navies, flags and ports written as they are stored
    for value, fields in _stored_names(linked.masked, index).items():
        said = [t for c in m.filters for t in (c.value, _label(m, c.field), *_country(c))]
        if any(norm(value) in norm(t) for t in said):
            continue
        columns = DATASETS[m.dataset or "positions"].fields
        here = [f for d, f in fields if d == m.dataset] or [
            f for f in sorted({f for _, f in fields}) if f in columns
        ]
        if len(here) == 1 and m.metric not in REGISTER:
            m.filters.append(Condition(field=here[0], value=value))
        else:
            names = " or ".join(sorted({f for _, f in fields}))
            unmet.append(f"{value} ({names}) in the question is not used")

    if m.metric in REGISTER:  # whole-register answers cannot be narrowed
        unmet += [f"{c.field} {c.op} {c.value} cannot be applied to {m.metric}" for c in m.filters]
        if m.date_from or m.date_to:
            unmet.append(f"the date cannot be applied to {m.metric}")

    # ---- numbers
    pool = [float(m.limit or 0), float(m.last_days or 0), float(m.page or 0)]
    for c in m.filters:
        with contextlib.suppress(ValueError):
            pool.append(float(c.value))
    words = " ".join(m.vessels + [c.value for c in m.filters]).translate(DIGITS)
    for n in linked.numbers:
        same = any(abs(p - k * n) < 1e-9 for p in pool for k in (1, 24, 7, 30))
        if not same and f"{n:g}" not in words.split() and n != len(m.vessels):
            unmet.append(f"the number {n:g} in the question is not used")
    for c in m.filters:
        f = DATASETS[m.dataset or "positions"].fields.get(c.field)
        if (
            c.field != "gap_hours"
            and c.field not in ("id", *RELATION_FIELDS)
            and f is None
            and not any(c.field in d.fields for d in DATASETS.values())
        ):
            unmet.append(f"{c.field} is not a field of {m.dataset}")
    return m.canonical(), known, unmet


#: Columns whose values are proper names: one of them in a question is always a constraint.
_NAMED = ("place", "navy", "flag", "theater", "destination", "dest_port", "origin")


def _stored_names(text: str, index: EntityIndex) -> dict[str, set[tuple[str, str]]]:
    """Stored proper names standing in the question -> the (dataset, field) that hold them."""
    words = f" {norm(text)} "
    found: dict[str, tuple[str, set[tuple[str, str]]]] = {}
    for dataset, fields in index.values.items():
        for f in _NAMED:
            for v in fields.get(f, []):
                n = norm(v)
                if len(n) >= 4 and not n.isdigit() and f" {n} " in words:
                    found.setdefault(n, (v, set()))[1].add((dataset, f))
    # "Suez Canal" also contains a stored "Suez": only the longest name counts
    return dict(got for n, got in found.items() if not any(n != o and n in o for o in found))


def _label(m: Meaning, name: str) -> str:
    f = DATASETS[m.dataset or "positions"].fields.get(name)
    return f"{f.en} {f.ar}" if f else ""


def _country(c: Condition) -> tuple[str, ...]:
    return COUNTRIES.get(c.value.upper(), ()) if c.field == "flag" else ()


def _key(i: Identity) -> str:
    return i.mmsi or i.imo or norm(i.name or "")


def _written(v: str, slots: Slots) -> bool:
    """The vessel string stands in the question (not invented by the LLM)."""
    return bool(norm(v)) and f" {norm(v)} " in f" {norm(slots.residual)} "


def _repeats(value: str, vessels: list[str], index: EntityIndex) -> bool:
    a = {_key(i) for i in index.by_id.get(value, []) or index.name_matches(value)}
    for v in vessels:
        if norm(v) == norm(value) or a & {
            _key(i) for i in index.by_id.get(v, []) or index.name_matches(v)
        }:
            return True
    return False


__all__ = ["Parsed", "Parser", "check", "compact", "fill"]
