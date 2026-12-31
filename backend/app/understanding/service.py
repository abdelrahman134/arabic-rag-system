"""Glue between the query pipeline and the understanding modules."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.generation.answer_state import MISSING_INPUT, NO_MATCH, NOT_PERMITTED, OUT_OF_COVERAGE
from app.services.rbac import ssb_role_ids
from app.services.storage import LocalStorage
from app.understanding import register
from app.understanding.answer import WHICH_VESSEL, describe, freshness, understood, write
from app.understanding.entities import norm
from app.understanding.examples import ExampleIndex, load
from app.understanding.execute import Outcome, month_year, run
from app.understanding.ground import grouped
from app.understanding.meaning import Meaning
from app.understanding.parser import TODAY_OR_EACH, Complete, Parsed, Parser
from app.understanding.register import NEEDS_VESSEL, REGISTER
from app.understanding.slots import extract
from app.understanding.store import Store, open_store
from app.understanding.values import words_of
from app.understanding.visual import visual

#: Turns of the conversation that are read again to recover the previous meaning.
CONTEXT_TURNS = 3
#: bge-m3 cosine needed to read an unknown filter value as a stored one, and its lead over the
#: second-best stored value.
VALUE_SIMILARITY = 0.7
VALUE_MARGIN = 0.05
_STATE = {
    "empty": NO_MATCH,
    "unknown_vessel": NO_MATCH,
    "ambiguous": MISSING_INPUT,
    "cannot": MISSING_INPUT,
    "unavailable": NOT_PERMITTED,
    "not_recorded": NO_MATCH,
    "ok": None,
    "last_seen": None,
    "clarify": MISSING_INPUT,
}

UNREADABLE = {
    "en": "I could not work out exactly what you are asking, so I did not guess. Could you say it "
    "in other words? For vessels, name the vessel, what you want to know (speed, distance, gaps, "
    "events) and the period; for documents, name the document or the topic.",
    "ar": "لم أتمكن من تحديد المطلوب بدقة، ولذلك لم أخمّن. هل يمكنك صياغة السؤال بطريقة أخرى؟ "
    "للسفن: اذكر اسم السفينة وما تريد معرفته (السرعة أو المسافة أو الانقطاعات أو الأحداث) والفترة، "
    "وللوثائق: اذكر اسم الوثيقة أو الموضوع.",
}

MODEL_DOWN = {
    "en": "The language model is not answering at the moment, so I could not read your question. "
    "Nothing is wrong with the question; please try again shortly.",
    "ar": "نموذج اللغة لا يستجيب حالياً، ولذلك لم أتمكن من قراءة سؤالك. "
    "لا توجد مشكلة في السؤال نفسه؛ يُرجى المحاولة مرة أخرى بعد قليل.",
}


@dataclass
class Understood:
    """What the pipeline needs to go on (documents) or to answer (vessel data)."""

    meaning: Meaning | None
    source: str
    text: str | None = None  # finished answer
    answer_state: str | None = None
    public: dict[str, Any] | None = None  # shown to the user / stored in traces
    file: dict[str, str] = field(default_factory=dict)
    sql: str = ""
    timings_ms: dict[str, float] = field(default_factory=dict)
    choices: list[str] = field(default_factory=list)  # full questions the user can click
    #: asked back although nothing in the question belongs to the vessel data: perhaps it is
    #: about a document
    unanchored: bool = False
    visual: dict[str, Any] | None = None  # table, chart and track for the chat
    #: "Data up to <time>", and a warning when a delivery is late
    freshness: str = ""
    failed: str = ""  # why the query could not be what was asked (for one more reading)
    #: a question that asks several things: the pipeline answers them one by one
    parts: list[str] = field(default_factory=list)


def _found_vessel(m: Meaning | None, store: Store) -> Meaning | None:
    """After "which vessel is the fastest?", "its gaps" are those of the vessel found."""
    if m is None or m.domain != "vessel_data" or m.group_by != "vessel" or m.limit != 1:
        return m
    out = run(m, store)
    if out.status != "ok" or not out.rows:
        return m
    found = str(out.rows[0].get("vessel") or "")
    names = {i.name for i in store.index.by_id.get(found, []) if i.name}
    changed = {"vessels": [names.pop() if len(names) == 1 else found]} if found else {}
    return m.model_copy(update=changed | {"group_by": None, "order": None, "limit": None})


#: Told to the model when the question turned out to be about all vessels.
ALL_VESSELS = (
    "the question is about all vessels or records, not about one unnamed vessel. Leave "
    "missing_info out and put every condition of the question into filters"
)
#: Told to the model when one lookup would answer only a part of the question.
SEVERAL = (
    "the question asks for two or more different things and this JSON answers only one of them. "
    "Give only domain and parts: one short complete question for each thing asked"
)


def _mismatch(p: Parsed, out: Understood) -> str:
    """What was asked but is not in the query that ran (empty: they agree)."""
    asked, ran = p.meaning, out.meaning
    if asked is None or ran is None or out.public is None or p.unmet:
        return ""
    if out.failed:
        return out.failed
    if ran.metric in REGISTER or out.answer_state == MISSING_INPUT:
        return ""
    names = {x.text for x in p.linked.mentions if x.how != "fuzzy"}
    used = {norm(v) for v in ran.vessels} | {norm(c.value) for c in ran.filters}
    lost = [n for n in names if norm(n) not in used and not ran.record_id]
    if lost:
        return f"the vessel {', '.join(lost)} of the question was not used"
    if p.slots.period and not (ran.date_from or ran.date_to):
        return "the date of the question was not used"
    return ""


def _within(part: Meaning, whole: Meaning) -> bool:
    """The part asks for the same thing with the same or fewer conditions."""

    def what(m: Meaning) -> tuple[object, ...]:
        rows = m.metric in ("records", "vessels", None) and m.agg in ("count", "list", None)
        return (m.domain, m.dataset, "rows") if rows else (m.domain, m.dataset, m.metric, m.agg)

    def said(m: Meaning) -> set[tuple[str, ...]]:
        keys = ("date_from", "date_to", "last_days", "hours", "group_by")
        times = [(k, str(getattr(m, k))) for k in keys if getattr(m, k)]
        return {(c.field, c.op, c.value) for c in m.filters} | set(times)

    # A part that lost a condition may also have lost the words that name the table.
    same = what(part) == what(whole) or (
        said(part) < said(whole) and what(part)[2:] == what(whole)[2:]
    )
    return same and set(part.vessels) <= set(whole.vessels) and said(part) <= said(whole)


def _anchored(p: Parsed) -> bool:
    """The question names something only the vessel data has: a vessel, an id or a place."""
    s = p.slots
    return bool(
        (p.linked and p.linked.mentions)
        or (p.meaning and p.meaning.vessels)
        or s.mmsi or s.imo or s.invalid_ids or s.records or s.coords
    )  # fmt: skip


class Understanding:
    """Parses, runs and words vessel questions; classifies all others."""

    def __init__(
        self,
        embedder: Any,
        complete: Complete,
        session_factory: Callable[[], Session],
        storage: LocalStorage,
        cache_dir: Path | None = None,
        extra_examples: Path | None = None,
    ) -> None:
        """``extra_examples``: human-verified examples (:mod:`app.understanding.review`)."""
        self._extra, self._cache_dir = extra_examples, cache_dir
        self.parser = Parser(self._examples(embedder), complete)
        self.session_factory, self.storage = session_factory, storage
        self.skip: Callable[[str], str | None] | None = None  # evaluation: leave-one-out

    def _examples(self, embedder: Any) -> ExampleIndex:
        bank = load()
        if self._extra is not None and self._extra.exists():
            bank += load.__wrapped__(self._extra)  # not cached: people add to this file
        return ExampleIndex(embedder, bank, cache_dir=self._cache_dir)

    def reload_examples(self) -> None:
        """Use the examples that were confirmed since the start."""
        self.parser.examples = self._examples(self.parser.examples.embedder)

    def ask(
        self, question: str, lang: str, roles: list[int], earlier: list[str], *, part: bool = False
    ) -> Understood:
        """``earlier``: the user's previous questions, oldest first. ``part``: the question is
        already one part of a longer one."""
        t: dict[str, float] = {}
        with (
            self.session_factory() as s,
            open_store(s, ssb_role_ids(s, list(roles)), self.storage) as store,
        ):
            t0 = time.perf_counter()
            previous = self._previous(earlier, store)
            skip = self.skip(question) if self.skip else None
            p = self.parser.parse(question, store.index, previous, skip=skip)
            t["understand"] = (time.perf_counter() - t0) * 1000
            if p.meaning is None:
                return self._not_understood(p, lang, t)
            if p.meaning.parts and not p.unmet:
                p = self._joined(p, store, previous, skip)
            if p.meaning is not None and p.meaning.parts and not p.unmet:
                return Understood(p.meaning, p.source, timings_ms=t, parts=p.meaning.parts)
            assert p.meaning is not None
            if p.meaning.domain != "vessel_data":
                return Understood(
                    p.meaning,
                    p.source,
                    timings_ms=t,
                    public={"domain": p.meaning.domain},
                )
            t0 = time.perf_counter()
            p = self._about_all(p, question, store, previous, skip)
            out = self._respond(p, store, lang, s, roles)
            problem = _mismatch(p, out)
            if problem:
                again = self.parser.repair(p, question, store.index, previous, problem, skip)
                if again is not None and again.meaning is not None and not again.unmet:
                    second = self._respond(again, store, lang, s, roles)
                    if not _mismatch(again, second) and second.answer_state is None:
                        out, p = second, again
            out.unanchored = out.answer_state == MISSING_INPUT and not _anchored(p)
            if not part:
                out.parts = self._all_parts(p, out, question, store, previous, skip)
                if out.parts and p.meaning is not None:
                    split = replace(p, meaning=Meaning(domain="vessel_data", parts=out.parts))
                    one = self._joined(split, store, previous, skip)
                    if one is not split and one.meaning is not None and not one.unmet:
                        out = self._respond(one, store, lang, s, roles)  # one table says it all
            if out.answer_state != MISSING_INPUT and out.text and not out.parts:
                out.freshness = freshness(out.meaning, store, lang, self._is_late(s, store))
            t["compute"] = (time.perf_counter() - t0) * 1000
            out.timings_ms = t
            if out.public is not None and (p.unsure or p.votes):
                out.public["reading"] = {"unsure": p.unsure, "votes": p.votes}
            return out

    @staticmethod
    def _is_late(s: Session, store: Store) -> bool:
        from app.ssb_import.schedule import is_late, schedule

        if not store.imported or store.until is None:
            return False
        return is_late(schedule(s), store.until.replace(tzinfo=UTC), datetime.now(UTC))

    def _joined(
        self, p: Parsed, store: Store, previous: Meaning | None, skip: str | None
    ) -> Parsed:
        """ "... for each navy in Aqaba and Djibouti" is one table, not one for every place."""
        assert p.meaning is not None
        parts = p.meaning.parts
        read = [self.parser.parse(parts[0], store.index, previous, skip=skip)]
        first = read[0].meaning
        if first is None or first.domain != "vessel_data" or first.limit:
            return p
        read += [self.parser.parse(q, store.index, previous, skip=skip) for q in parts[1:]]
        ms = [r.meaning for r in read if r.meaning is not None]
        if any(r.unmet for r in read):
            return p
        by = {m.group_by for m in ms if m.group_by}
        if len(by) == 1 and len(ms) == len(parts) and any(not m.group_by for m in ms):
            # "count the ships bound for Egypt" + "by flag": one table with every condition
            whole = next(m for m in ms if m.group_by).model_copy(deep=True)
            every = {(c.field, c.op, c.value): c for m in ms for c in m.filters}
            whole.filters = list(every.values())
            if whole.agg == "count" and all(_within(m, whole) for m in ms):
                read[0].meaning = whole.canonical()
                return read[0]
        if not first.filters or not (first.group_by or first.agg == "count"):
            return p

        def rest(m: Meaning, field: str) -> str:
            d = m.model_dump(exclude={"filters", "confidence", "missing_info"})
            left = sorted((c.field, c.op, c.value) for c in m.filters if c.field != field)
            return str((d, left))

        for name in {c.field for c in first.filters} - {first.group_by}:
            values = [[c for c in m.filters if c.field == name] for m in ms]
            one = all(len(v) == 1 and v[0].op == "=" for v in values)
            if one and len(values) == len(ms) and len({rest(m, name) for m in ms if m}) == 1:
                joined = first.model_copy(deep=True)
                joined.filters += [v[0] for v in values[1:]]
                joined = joined.canonical()
                if p.evidence:  # "for each navy" may be lost in the single questions
                    joined = grouped(joined, p.evidence, previous)
                read[0].meaning = joined
                return read[0]
        return p

    def _all_parts(
        self,
        p: Parsed,
        out: Understood,
        question: str,
        store: Store,
        previous: Meaning | None,
        skip: str | None,
    ) -> list[str]:
        """The single questions, when one lookup answered only a part of what was asked."""
        if out.answer_state is not None or p.source == "example" or p.meaning is None:
            return []
        if p.evidence and p.evidence.about().get("things") == 1:
            return []  # one thing was asked, and it was answered
        if not self.parser.leaves_out(question, out.text or ""):
            return []
        again = self.parser.repair(p, question, store.index, previous, SEVERAL, skip)
        if again is None or again.meaning is None or again.unmet:
            return []
        parts = again.meaning.parts
        whole = question.strip(" ?؟.").casefold()
        words = set(words_of(question))
        parts = [x for x in parts if words & set(words_of(x))]  # made up, not asked
        if len(parts) < 2:
            return []
        # A "part" that is the whole question: nothing was missing, the rest is made up.
        if any(x.strip(" ?؟.").casefold() == whole for x in parts):
            return []
        for q in parts:
            read = self.parser.parse(q, store.index, previous, skip=skip).meaning
            if read is None or not _within(read, p.meaning):
                return parts
        return []  # the parts ask for nothing new, they only lose conditions

    def _about_all(
        self, p: Parsed, question: str, store: Store, previous: Meaning | None, skip: str | None
    ) -> Parsed:
        """Before the user is asked "which vessel?", make sure that one vessel is meant."""
        m = p.meaning
        if m is None or p.unmet or m.vessels or m.record_id or p.source == "example":
            return p
        if m.missing_info != "vessel" or self.parser.about_one_vessel(question):
            return p
        again = self.parser.repair(p, question, store.index, previous, ALL_VESSELS, skip)
        if again is not None and again.meaning is not None and not again.unmet:
            p = again
        assert p.meaning is not None
        p.meaning = p.meaning.model_copy(update={"missing_info": None}).canonical()
        return p

    def _previous(self, earlier: list[str], store: Store) -> Meaning | None:
        """The meaning the conversation has reached, with the vessel it is now about."""
        previous: Meaning | None = None
        for q in earlier[-CONTEXT_TURNS:]:
            m = self.parser.parse(q, store.index, previous).meaning
            for part in m.parts if m else []:
                m = self.parser.parse(part, store.index, previous).meaning
                previous = _found_vessel(m, store) or previous
            if m is not None and not m.parts:
                previous = _found_vessel(m, store) or previous
        return previous

    @staticmethod
    def _not_understood(p: Parsed, lang: str, t: dict[str, float]) -> Understood:
        """No meaning after two attempts: say so. Nothing else decides what was asked."""
        return Understood(
            None,
            "none",
            (MODEL_DOWN if p.error == "llm_unavailable" else UNREADABLE)[lang],
            MISSING_INPUT,
            {"domain": "unknown"},
            timings_ms=t,
        )

    def _respond(
        self, p: Parsed, store: Store, lang: str, session: Session, roles: list[int]
    ) -> Understood:
        m = p.meaning
        assert m is not None
        ar = lang == "ar"
        if m.not_stored:
            return self._not_stored(p, m, lang)
        ask = self._months(p, m, store, ar)
        if ask is None and m.missing_info == "vessel" and not (m.vessels or m.record_id):
            ask = WHICH_VESSEL["ar" if ar else "en"]
        if ask is None and TODAY_OR_EACH in p.unmet:
            ask = (
                "هل تقصد اليوم فقط، أم عددًا لكل يوم على حدة؟"
                if ar
                else "Do you mean today only, or a number for each day?"
            )
        if ask is None and p.unmet:
            what = (
                "، ".join(_plain(u, True) for u in p.unmet)
                if ar
                else "; ".join(_plain(u, False) for u in p.unmet)
            )
            ask = (
                (
                    f"لم أتمكن من استخدام كل ما ورد في سؤالك ({what})، "
                    "فلم أجب حتى لا أجيب عن سؤال آخر. "
                    "هل يمكنك إعادة صياغته؟"
                )
                if ar
                else (
                    f"I could not use everything in your question ({what}), so I did not answer a "
                    "different one. Could you rephrase it?"
                )
            )
        if ask is not None:
            return Understood(m, p.source, ask, MISSING_INPUT, describe(m))
        if m.metric in NEEDS_VESSEL and not m.vessels:
            return Understood(m, p.source, WHICH_VESSEL[lang], MISSING_INPUT, describe(m))
        if m.metric in REGISTER:
            r = register.answer(m, lang, session, roles, self.storage)
            public = describe(m) | {"understood": register.label(m, lang)}
            state = None if r.sql else NOT_PERMITTED
            return Understood(m, p.source, r.text, state, public, r.file or {}, r.sql)
        out: Outcome = run(m, store, p.known)
        if out.status == "cannot" and out.problem and out.problem[0] == "value" and out.options:
            near = self._nearest_value(out.problem[1], store, out.meaning)
            # only a similar name: used when the model agrees that the question says it
            if near is not None and self.parser.stated(p.slots.residual, f"{near}") is not True:
                near = None
            if near is not None:
                for c in m.filters:
                    if c.value == out.problem[1]:
                        c.value = near
                out = run(m, store, p.known)
        public = describe(out.meaning)
        if out.status in ("ok", "empty", "not_recorded", "last_seen"):
            public["understood"] = understood(out, store, lang)
        file = store.sources.get(out.meaning.dataset or "", {})
        res = Understood(
            out.meaning,
            p.source,
            write(out, store, lang),
            _STATE[out.status],
            public,
            file,
            f"{out.sql}\nparams: {out.params}" if out.sql else "",
        )
        res.visual = visual(out, store, lang)
        if out.status == "cannot" and out.problem:
            res.failed = (
                f"{out.problem[0]} {out.problem[1]} does not exist in dataset {m.dataset}"
                f" with metric {m.metric}"
            )
        if out.status == "empty" and out.meaning.date_from:
            res.answer_state = OUT_OF_COVERAGE
        if out.status == "ambiguous" and out.problem:
            q = p.slots.residual
            res.choices = [
                q.replace(out.problem[1], f"MMSI {v.mmsi}") for v in out.vessels if v.mmsi
            ]
        return res

    @staticmethod
    def _not_stored(p: Parsed, m: Meaning, lang: str) -> Understood:
        """No table holds the asked fact: say so in the user's words, offer nothing instead."""
        ids = [p.known[v][0] for v in m.vessels if len(p.known.get(v, [])) == 1]
        named = [f"{i.name} (MMSI {i.mmsi})" if i.name and i.mmsi else i.label for i in ids]
        named = named if len(named) == len(m.vessels) else list(m.vessels)
        if lang == "ar":
            who = " للسفينة " + " و".join(named) if named else ""
            text = (
                f"هذه المعلومة غير مسجلة: لا تتضمن بيانات السفن شيئًا عن «{m.not_stored}»{who}، "
                "ولذلك لا أستطيع الإجابة."
            )
        else:
            who = " for " + " and ".join(named) if named else ""
            text = (
                f"This is not recorded: the vessel data holds nothing about “{m.not_stored}”{who}, "
                "so I cannot answer it."
            )
        return Understood(m, p.source, text, NO_MATCH, describe(m))

    def _nearest_value(self, text: str, store: Store, m: Meaning) -> str | None:
        """The stored value closest in meaning (Greek Navy -> Hellenic Navy), if one is clearly
        closest. The answer names the value used, so the user sees the reading."""
        stored = [
            v
            for c in m.filters
            if c.value == text
            for v in store.values.get(m.dataset or "", {}).get(c.field, [])
        ][:300]
        if len(stored) < 2:
            return None
        vec = self.parser.examples.embedder.embed([text, *stored])
        sims = sorted(
            (
                (sum(a * b for a, b in zip(vec[0], v, strict=True)), s)
                for v, s in zip(vec[1:], stored, strict=True)
            ),
            reverse=True,
        )
        clear = sims[0][0] >= VALUE_SIMILARITY and sims[0][0] - sims[1][0] >= VALUE_MARGIN
        return sims[0][1] if clear else None

    @staticmethod
    def _months(p: Parsed, m: Meaning, store: Store, ar: bool) -> str | None:
        """A month named without a year: use the only year the data has, or ask."""
        if not p.slots.bare_months or p.slots.dates:
            return None
        month = p.slots.bare_months[0]
        years = month_year(store, m.dataset or "positions", month)
        if m.date_from:  # carried over from the previous question
            years = [int(m.date_from[:4])]
        if len(years) > 1:
            opts = ", ".join(map(str, years))
            return (
                f"أي سنة تقصد؟ البيانات تتضمن هذا الشهر في: {opts}."
                if ar
                else f"Which year do you mean? The data has this month in: {opts}."
            )
        if years:
            span = extract(f"{years[0]:04d}-{month:02d}").period
            if span:
                m.date_from, m.date_to = span
            return None
        return (
            "لا تتضمن البيانات هذا الشهر. اذكر الشهر والسنة من فضلك."
            if ar
            else "The data does not contain this month. Please give the month and the year."
        )


def _plain(problem: str, ar: bool) -> str:
    """Reader-facing form of a check problem."""
    if problem.startswith("the number "):
        n = problem.split()[2]
        return f"الرقم {n}" if ar else f"the number {n}"
    if problem.startswith('"'):  # the words of the question that no condition uses
        words = problem[1:].split('"')[0]
        return f"«{words}»" if ar else f"“{words}”"
    if "date" in problem:
        return "التاريخ" if ar else "the date"
    return "أحد الشروط" if ar else "one of the conditions"
