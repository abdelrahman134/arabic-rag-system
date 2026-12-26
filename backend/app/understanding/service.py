"""Glue between the query pipeline and the understanding modules."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.generation.answer_state import MISSING_INPUT, NO_MATCH, NOT_PERMITTED, OUT_OF_COVERAGE
from app.services.rbac import ssb_role_ids
from app.services.storage import LocalStorage
from app.understanding import register
from app.understanding.answer import WHICH_VESSEL, describe, understood, write
from app.understanding.examples import ExampleIndex, load
from app.understanding.execute import Outcome, month_year, run
from app.understanding.meaning import Meaning
from app.understanding.parser import Complete, Parsed, Parser
from app.understanding.register import NEEDS_VESSEL, REGISTER
from app.understanding.slots import extract
from app.understanding.store import Store, open_store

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
    "clarify": MISSING_INPUT,
}

UNREADABLE = {
    "en": "I could not work out exactly what you are asking about the vessel data, so I did not "
    "guess. Please name the vessel, what you want to know (for example speed, distance, gaps or "
    "number of events) and the period.",
    "ar": "لم أتمكن من تحديد المطلوب من بيانات السفن بدقة، ولذلك لم أخمّن. اذكر من فضلك اسم السفينة "
    "وما تريد معرفته (مثل السرعة أو المسافة أو الانقطاعات أو عدد الأحداث) والفترة.",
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
        bank = load()
        if extra_examples is not None and extra_examples.exists():
            bank += load(extra_examples)
        self.parser = Parser(ExampleIndex(embedder, bank, cache_dir=cache_dir), complete)
        self.session_factory, self.storage = session_factory, storage
        self.skip: Callable[[str], str | None] | None = None  # evaluation: leave-one-out

    def ask(self, question: str, lang: str, roles: list[int], earlier: list[str]) -> Understood:
        """``earlier``: the user's previous questions, oldest first."""
        t: dict[str, float] = {}
        with (
            self.session_factory() as s,
            open_store(s, ssb_role_ids(s, list(roles)), self.storage) as store,
        ):
            t0 = time.perf_counter()
            previous: Meaning | None = None
            for q in earlier[-CONTEXT_TURNS:]:
                previous = self.parser.parse(q, store.index, previous).meaning or previous
            skip = self.skip(question) if self.skip else None
            p = self.parser.parse(question, store.index, previous, skip=skip)
            t["understand"] = (time.perf_counter() - t0) * 1000
            if p.meaning is None:
                return self._not_understood(p, lang, t)
            if p.meaning.domain != "vessel_data":
                return Understood(
                    p.meaning,
                    p.source,
                    timings_ms=t,
                    public={"domain": p.meaning.domain},
                )
            t0 = time.perf_counter()
            out = self._respond(p, store, lang, s, roles)
            out.unanchored = out.answer_state == MISSING_INPUT and not _anchored(p)
            t["compute"] = (time.perf_counter() - t0) * 1000
            out.timings_ms = t
            return out

    @staticmethod
    def _not_understood(p: Parsed, lang: str, t: dict[str, float]) -> Understood:
        """No meaning at all (LLM down or unusable twice). A question about vessels is asked back:
        the document lane must not guess a number for it. Anything else is a document question."""
        about_vessels = bool(p.slots.records or p.slots.mmsi or p.slots.imo) or (
            p.nearest_domain == "vessel_data"
        )
        if not about_vessels:
            m = Meaning(domain="documents", task="fact")
            return Understood(m, "none", timings_ms=t, public={"domain": "documents"})
        return Understood(
            Meaning(domain="vessel_data"),
            "none",
            (MODEL_DOWN if p.error == "llm_unavailable" else UNREADABLE)[lang],
            MISSING_INPUT,
            {"domain": "vessel_data"},
            timings_ms=t,
            unanchored=p.error != "llm_unavailable" and not _anchored(p),
        )

    def _respond(
        self, p: Parsed, store: Store, lang: str, session: Session, roles: list[int]
    ) -> Understood:
        m = p.meaning
        assert m is not None
        ar = lang == "ar"
        ask = self._months(p, m, store, ar)
        if ask is None and m.missing_info == "vessel" and not (m.vessels or m.record_id):
            ask = WHICH_VESSEL["ar" if ar else "en"]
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
            if near is not None:
                for c in m.filters:
                    if c.value == out.problem[1]:
                        c.value = near
                out = run(m, store, p.known)
        public = describe(out.meaning)
        if out.status in ("ok", "empty", "not_recorded"):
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
        if out.status == "empty" and out.meaning.date_from:
            res.answer_state = OUT_OF_COVERAGE
        if out.status == "ambiguous" and out.problem:
            q = p.slots.residual
            res.choices = [
                q.replace(out.problem[1], f"MMSI {v.mmsi}") for v in out.vessels if v.mmsi
            ]
        return res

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
    if "date" in problem:
        return "التاريخ" if ar else "the date"
    return "أحد الشروط" if ar else "one of the conditions"
