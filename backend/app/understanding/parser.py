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
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from typing import Any

from pydantic import ValidationError

from app.generation.prompts import PromptTemplate, load_prompt
from app.understanding.entities import EntityIndex, Identity, Linked, Mention, norm
from app.understanding.examples import Example, ExampleIndex, by_structure, diverse
from app.understanding.ground import Evidence, gather, ground
from app.understanding.layer import COUNTRIES, DATASETS
from app.understanding.meaning import GROUPS, Condition, Meaning, json_schema
from app.understanding.names import Spoken, is_country, short, spoken_names, stored
from app.understanding.register import REGISTER
from app.understanding.relations import RELATION_FIELDS
from app.understanding.slots import DIGITS, Slots, extract, numbers_in
from app.understanding.values import ValueIndex, find, words_of

logger = logging.getLogger(__name__)
#: (prompt, values) -> completion text or None when the LLM is unavailable
Complete = Callable[[PromptTemplate, dict[str, str]], str | None]
EXAMPLES_SHOWN = 4
#: A meaning of a kind that none of the nearest verified examples has is not trusted at once.
NEAR_GROUPS = 8
#: Other example sets shown when an unsure question is read again (positions in the ranking).
_ARABIC = re.compile(r"[\u0621-\u064a]")
_YES_NO = {"yes", "no", "1", "0", "true", "false", "y", "n", "نعم", "لا"}
#: "the name of the captain" is not the name of a ship
_NAMES = ("name", "ship", "source", "class", "status")
OTHER_VIEWS = ((0, 4, 5, 6), (2, 1, 7, 8))


@dataclass
class Parsed:
    """The checked meaning and how it was obtained."""

    meaning: Meaning | None
    source: str  # example | llm | llm_repaired | none
    slots: Slots
    linked: Linked
    known: dict[str, list[Identity]] = field(default_factory=dict)
    #: things written in the question that the meaning does not account for
    unmet: list[str] = field(default_factory=list)
    error: str | None = None
    #: why the reading is not trusted at once (empty: trusted)
    unsure: list[str] = field(default_factory=list)
    votes: int = 0  # readings that agreed, when the question was read three times
    spoken: list[Spoken] = field(default_factory=list)  # stored names written in Arabic
    evidence: Evidence | None = None  # words, linked values and numbers of the question


def _prompt(name: str, version: str = "v1", **update: Any) -> PromptTemplate:
    """A prompt whose version carries a hash of its text and schema: replies are cached by version,
    so an edited prompt never gets the replies of the text before."""
    p = load_prompt("understanding", name, version).model_copy(update=update)
    text = json.dumps([p.system, p.user, p.json_schema], sort_keys=True, ensure_ascii=False)
    tag = hashlib.sha256(text.encode()).hexdigest()[:8]
    return p.model_copy(update={"version": f"{version}-{tag}"})


def _facts() -> str:
    """Every column in words, once: what "not stored" is measured against."""
    names = dict.fromkeys(
        " / ".join(dict.fromkeys((f.en, *f.also)))
        for d in DATASETS.values()
        for f in d.fields.values()
        if f.column not in ("nav_status", "cog", "source")
    )
    more = (
        "distance travelled, silent periods (gaps), movement, events with their type and severity"
    )
    return f"{', '.join(names)}, {more}"


FACTS = _facts()
#: what can be counted: one entry for each table
COUNTED = "how many " + ", ".join(d.row_en[1] for d in DATASETS.values()) + " there are"
#: how the answer names the fact that "why ...?" asks for
REASON = ("reason", "السبب")
#: columns a result can be split by, in any table
COLUMNS = [g for g in GROUPS if g not in ("vessel", "day", "month")]
#: what the question wants to get, as the combined check says it
KINDS = ["not stored", "value", "names", "ships", "rows", *COLUMNS]


def _asks() -> PromptTemplate:
    p = load_prompt("understanding", "asks")
    schema = json.loads(json.dumps(p.json_schema))
    schema["properties"]["kind"]["enum"] = KINDS
    schema["properties"]["per"]["enum"] = [*GROUPS, "nothing"]
    return _prompt("asks", json_schema=schema)


def prompt() -> PromptTemplate:
    """Parser prompt with its schema."""
    return _prompt("parse", "v2", json_schema=json_schema())


def _static_values() -> dict[str, str]:
    datasets = "\n  ".join(
        f"- {d.name}: {d.definition or d.description}" for d in DATASETS.values()
    )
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
    d = (
        m.model_dump(exclude_defaults=True, exclude_none=True, by_alias=True)
        if isinstance(m, Meaning)
        else m
    )
    d = {k: v for k, v in d.items() if k not in ("compare", "confidence", "hours", "clock")}
    if d.get("filters"):  # the quoted words first: the model reads them before it names the value
        order = ("from", "field", "op", "value")
        d["filters"] = [{k: c[k] for k in order if k in c} for c in d["filters"]]
    if d.get("domain") == "documents" and "task" not in d:
        d["task"] = "fact"
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


class Parser:
    """Stateless; one instance per process."""

    def __init__(self, examples: ExampleIndex, complete: Complete) -> None:
        self.examples, self.complete = examples, complete
        self.prompt = prompt()
        self.whose = _prompt("whose")
        self.covers = _prompt("covers")
        self.bound = _prompt("bound")
        self.states = _prompt("states")
        self.per = _prompt("per")
        self.role = _prompt("role")
        self.single = _prompt("single")
        self.end = _prompt("end")
        self.asks = _asks()
        self.stored = _prompt("stored")
        self.clock = _prompt("clock")
        self.vote = False  # read an unsure question three times

    def parse(
        self,
        question: str,
        index: EntityIndex,
        previous: Meaning | None = None,
        *,
        skip: str | None = None,
    ) -> Parsed:
        """The checked reading; an unsure one is confirmed by a majority or withdrawn."""
        out = self._parse(question, index, previous, skip=skip)
        out = self._limits(question, out)
        if out.meaning is None or out.source == "example" or not (out.unsure and self.vote):
            return out
        readings = [out]
        for view in OTHER_VIEWS:
            raw = self._ask(question, index, previous, skip, view)
            m, _ = _load(raw) if raw else (None, "")
            if m is not None:
                p = Parsed(
                    None, "none", out.slots, out.linked, unsure=out.unsure, spoken=out.spoken
                )
                readings.append(self._checked(p, m, "llm", index, previous))
        same = {id(r): sum(_same(r, x) for x in readings) for r in readings}
        best = max(readings, key=lambda r: same[id(r)])
        best.votes = same[id(best)]
        if best.votes < 2 and not best.unmet:
            best.unmet = ["the question can be read in more than one way"]
        return best

    def _ask(
        self,
        question: str,
        index: EntityIndex,
        previous: Meaning | None,
        skip: str | None,
        view: tuple[int, ...],
    ) -> str | None:
        linked = index.link(extract(question))
        groups = diverse(self.examples.nearest(linked.masked, 60, skip=skip), max(view) + 1)
        shown = [groups[i] for i in view if i < len(groups)]
        return self.complete(self.prompt, _values(question, shown, previous))

    def _parse(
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
        hits = self.examples.nearest(linked.masked, 60, skip=skip)
        out.spoken = spoken_names(linked.masked, index, self.examples.embedder)
        out.evidence = self._evidence(question, slots, linked, out.spoken, index)
        if out.evidence:
            hits = by_structure(hits, [x.fields for x in out.evidence.links if x.homes])
        near = diverse(hits, NEAR_GROUPS)
        values = _values(question, near[:EXAMPLES_SHOWN], previous, out.spoken, out.evidence)
        raw = self.complete(self.prompt, values) or self.complete(self.prompt, values)
        if raw is None:  # tried twice: say so, never guess from words or from a neighbour
            out.error = "llm_unavailable"
            return out
        m, error = _load(raw)
        if m is not None and out.evidence:
            out.meaning, out.source = m, "llm"
            if self.names_a_document(question, out):  # the tables would answer something else
                out.meaning = Meaning(domain="documents")
                return out
            words = self.not_stored(question, m, out.evidence)
            if words:
                when, _, _, now = self.moment(question)
                if when == "now" and now in question:
                    # "Where is X now?": the newest record is meant, no live signal
                    again = self._parse(question.replace(now, " ", 1), index, previous, skip=skip)
                    if again.meaning is not None and not again.meaning.not_stored:
                        again.meaning.clock = "now"
                        return again
                return self._refused(out, words)
            out.meaning = None
            if m.not_stored:
                error = f'"{m.not_stored}" is a stored fact: give its metric'
                m = None
        if m is not None:
            out = self._checked(out, m, "llm", index, previous)
            out.unsure = _doubts(out, near)
            if not out.unmet:
                return out
            error = "; ".join(out.unmet)
        fix = values | {
            "context": values["context"] + f"Your previous JSON was {raw.strip()[:400]}\n  "
            f"Problem: {error}. Correct it.\n  "
        }
        raw2 = self.complete(self.prompt, fix)
        m2, error2 = _load(raw2) if raw2 is not None else (None, "unavailable")
        if m2 is not None and m2.not_stored and out.evidence:
            # read twice as not stored, and the combined check says the same: that is decided
            fact = m2.not_stored if find(m2.not_stored, out.evidence.words) else ""
            kind = out.evidence.about().get("kind")
            if fact and kind == "not stored" and not _is_stored(fact, m2, True):
                return self._refused(out, fact)
        if m2 is not None:
            again = self._checked(
                Parsed(None, "none", slots, linked, spoken=out.spoken, evidence=out.evidence),
                m2,
                "llm_repaired",
                index,
                previous,
            )
            again.unsure = ["repaired", *_doubts(again, near)]
            if out.meaning is None or len(again.unmet) <= len(out.unmet):
                return again
        out.error = error2 if out.meaning is None else None
        return out

    @staticmethod
    def _refused(out: Parsed, fact: str) -> Parsed:
        """ "Not recorded", about the ships that the question names."""
        ships = [x.text for x in out.linked.mentions]
        out.meaning = Meaning(domain="vessel_data", not_stored=fact, vessels=ships)
        out.source, out.error = "llm", None
        out.known = {x.text: x.matches for x in out.linked.mentions if x.matches}
        return out

    def _evidence(
        self, question: str, slots: Slots, linked: Linked, spoken: list[Spoken], index: EntityIndex
    ) -> Evidence | None:
        if index.value_index is None:
            index.value_index = ValueIndex(index.values)
        moment = cache(lambda: self.moment(question))
        if spoken:  # "وصل امبارح" (arrived yesterday) sounds like Salalah: words that name the
            taken = set(words_of(moment()[3]))  # time are not the name of a place as well
            spoken[:] = [
                x
                for x in spoken
                if not taken & set(words_of(x.words))
                and not (
                    short(x.name)
                    and self.stated(question, f'"{x.words}" is the name of the place {x.name}')
                    is False
                )
            ]
        out = gather(slots, linked, spoken, index.value_index, lambda c: self.stated(question, c))
        about = out.about = cache(lambda: self.asked(question))
        out.whose = lambda taken: self.whose_ships(about(), question, taken)
        out.per = lambda options, taken, read="": self.lines(
            about(), question, options, taken, read
        )
        out.split = lambda options: self.third(question, options)
        out.counted = lambda options: self.wanted(about(), question, options)
        out.without = lambda words: self.unwanted(question, words)
        out.clock = lambda: moment()[:3]
        out.clock_words = lambda: moment()[3]
        return out

    def moment(self, question: str) -> tuple[str, int, str, str]:
        """The time limit that counts from now: (when, n, unit, the words of the question)."""
        none = ("", 0, "", "")
        raw = self.complete(self.clock, {"question": question.strip()}) or ""
        try:
            d = json.loads(raw)
            words, when = str(d["words"]).strip(), str(d["when"])
            n, unit = int(d.get("n") or 0), str(d.get("unit") or "")
        except (ValueError, KeyError, TypeError):
            return none
        if when == "none" or not words or not find(words, words_of(question)):
            return none
        if when == "last" and (n < 1 or unit not in ("hour", "day", "week", "month")):
            return none
        written = numbers_in(words.translate(DIGITS))
        if when == "last" and written and n not in written:
            return none
        return when, n, unit, words

    def asked(self, question: str) -> dict[str, Any]:
        """What the question asks for, in one call; {} when the model gives no usable answer."""
        values = {"question": question.strip(), "facts": FACTS, "columns": ", ".join(COLUMNS)}
        try:
            d = json.loads(self.complete(self.asks, values) or "")
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    @staticmethod
    def _words(about: dict[str, Any], key: str, question: str) -> str:
        """The quoted words, when they are in the question. For what is asked ("get") at least
        half of them must be: a small word is easily written in another form (كم for كام)."""
        words = str(about.get(key) or "").strip()
        if not words or find(words, words_of(question)):
            return words
        said = words.split()
        kept = [w for w in said if find(w, words_of(question))]
        return " ".join(kept) if key == "get" and 2 * len(kept) >= len(said) else ""

    def whose_ships(self, about: dict[str, Any], question: str, taken: str = "") -> str:
        """The tracked ships ("ours"), the "others" in the area, "unsaid", or "" (no answer).

        ``taken``: the words of the conditions, which say nothing about this."""
        ships = str(about.get("ships") or "")
        if ships == "unsaid":
            return ships
        words = words_of(self._words(about, "whose", question))
        if ships not in ("ours", "others") or not words or set(words) <= set(words_of(taken)):
            return ""
        return ships

    def wanted(self, about: dict[str, Any], question: str, columns: list[str]) -> str:
        """ "rows", "ships", "names" or a column; "" when nothing of this is said."""
        kind = str(about.get("kind") or "")
        if kind in COLUMNS:
            kind = _here(kind, columns)
            if kind not in columns:  # "different destinations", called places
                get = words_of(self._words(about, "get", question))
                named = [c for c in columns if any(find(t, get) for t in _titled(c))]
                kind = named[0] if len(named) == 1 else kind
        if kind not in ("rows", "ships", "names", *columns):
            return ""
        return kind if self._words(about, "get", question) else ""

    def lines(
        self,
        about: dict[str, Any],
        question: str,
        options: list[str],
        taken: str = "",
        read: str = "",
    ) -> str:
        """What the result is split by, "nothing", or "" (no usable answer).

        ``read``: the split of the first reading. When both name the same one, it stands."""
        per = _here(str(about.get("per") or ""), options)
        words = self._words(about, "split", question)
        if per == "nothing":
            asked = [w for w in words_of(words) if w not in words_of(taken)]
            # "by type" is quoted as a split, and the first reading split by the type
            return read if read and any(_heads_in(t, asked) for t in _titled(read)) else per
        if per == "vessel" and not words and self.wanted(about, question, []) == "names":
            return per  # "which ships ..." asks for one line for each ship
        rest = [w for w in words_of(words) if w not in words_of(taken)]
        named = {o for o in options for f in _titled(o) if find(f, rest)}
        if len(named) == 1:
            return named.pop()  # the column is written in the question
        if per in ("vessel", "day", "month") and rest:
            return per
        if per in options and str(about.get("split") or "").strip():
            left = [w for w in words_of(question) if w not in words_of(taken)]
            if (rest and per == read) or any(find(t, left) for t in _titled(per)):
                return per  # "لكل ميناء" for the destination; "per navy" quoted for "لكل بحرية"
        if not per and not about:
            return ""
        return self.split_by(question, options, taken)  # not sure: looked at once more, alone

    def third(self, question: str, options: list[str]) -> str:
        """The third reading of the split, compared with the first one: its quote does not matter.
        "" when there is no usable reply."""
        raw = (
            self.complete(
                self._per(options), {"question": question.strip(), "options": ", ".join(options)}
            )
            or ""
        )
        try:
            return str(json.loads(raw)["per"]).strip()
        except (ValueError, KeyError, TypeError):
            return ""

    def _per(self, options: list[str]) -> PromptTemplate:
        schema = json.loads(json.dumps(self.per.json_schema or {}))
        schema["properties"]["per"]["enum"] = [*options, "nothing"]
        return self.per.model_copy(update={"json_schema": schema})

    def split_by(self, question: str, options: list[str], taken: str = "") -> str:
        """What the result is split by, "nothing", or "" when the model gives no usable answer.

        ``taken``: the words of the conditions. They say which rows count, not how to split them."""
        prompt = self._per(options)
        quote: list[str] = []
        loose: list[str] = []
        said = self._quoted(prompt, "per", question, {"options": ", ".join(options)}, quote, loose)
        if not said and loose and loose[0] in options:
            # A wrong quote, but the column is written in the question: "by fleet, only in ..."
            rest = [w for w in words_of(question) if w not in words_of(taken)]
            return loose[0] if any(find(t, rest) for t in _titled(loose[0])) else ""
        if said not in options:
            return said
        if taken and set(quote) <= set(words_of(taken)):
            quote = [w for w in words_of(question) if w not in words_of(taken)]
            said = ""
        named = {o for o in options for f in _titled(o) if find(f, quote)}
        return named.pop() if len(named) == 1 else said  # "by their flag state" is the flag

    def _quoted(
        self,
        prompt: PromptTemplate,
        key: str,
        question: str,
        more: dict[str, str],
        quote: list[str] | None = None,
        loose: list[str] | None = None,
    ) -> str:
        """The answer, when the words it quotes are in the question. A wrong quote proves nothing,
        neither that the words are there nor that they are not (``loose``: such an answer)."""
        raw = self.complete(prompt, {"question": question.strip()} | more) or ""
        try:
            d = json.loads(raw)
            words, value = str(d["words"]).strip(), str(d[key]).strip()
        except (ValueError, KeyError, TypeError):
            return ""
        if quote is not None:
            quote += words_of(words)
        none = value in ("unsaid", "nothing")
        if none or find(words, words_of(question)):
            return value
        if loose is not None:
            loose.append(value)
        return ""

    def unwanted(self, question: str, value: str) -> bool:
        """Is the named value excluded ("except the Greek ones")?"""
        raw = self.complete(self.role, {"question": question.strip(), "value": value})
        return '"except"' in (raw or "")

    def stated(self, question: str, condition: str) -> bool | None:
        """Does the question say this condition?"""
        raw = self.complete(self.states, {"question": question.strip(), "condition": condition})
        return True if '"yes"' in (raw or "") else False if '"no"' in (raw or "") else None

    def about_one_vessel(self, question: str) -> bool:
        """Does the question point at one vessel without naming it? (True when unsure.)"""
        raw = self.complete(self.whose, {"question": question.strip()})
        return '"all"' not in (raw or "")

    def leaves_out(self, question: str, answer: str) -> bool:
        """Was something asked that the answer says nothing about? (False when unsure.)"""
        said = answer.replace(" [1]", "")[:500]
        raw = self.complete(self.covers, {"question": question.strip(), "answer": said})
        return '"no"' in (raw or "")

    def repair(self, out: Parsed, question: str, index: EntityIndex, previous: Meaning | None,
               problem: str, skip: str | None = None) -> Parsed | None:  # fmt: skip
        """One more reading after the data showed that ``out`` cannot be what was asked."""
        if out.meaning is None or out.source not in ("llm", "llm_repaired"):
            return None
        near = diverse(self.examples.nearest(out.linked.masked, 60, skip=skip), EXAMPLES_SHOWN)
        values = _values(question, near, previous, out.spoken, out.evidence)
        values["context"] += (
            f"Your previous JSON was {compact(out.meaning)}\n  Problem: {problem}. Correct it.\n  "
        )
        raw = self.complete(self.prompt, values)
        m, _ = _load(raw) if raw else (None, "")
        if m is None:
            return None
        p = Parsed(None, "none", out.slots, out.linked, unsure=["repaired"], spoken=out.spoken)
        p.evidence = out.evidence
        return self._limits(question, self._checked(p, m, "llm_repaired", index, previous))

    def names_a_document(self, question: str, out: Parsed) -> bool:
        """ "How many ships does the May report mention?" is not counted in the tables."""
        m = out.meaning
        if m is None or m.domain != "vessel_data" or m.parts or out.evidence is None:
            return False
        if m.record_id:  # an exact record ID already says where the answer is
            return False
        return bool(self._words(out.evidence.about(), "document", question))

    def not_stored(self, question: str, m: Meaning, e: Evidence) -> str:
        """The words that name an asked fact which no table holds; "" when it is stored.

        One reading alone never decides it: the fact is looked up in the list. That is also done
        when one reading counts records and the other says that a value is asked. A fact that names
        a stored column, or only words that the reading already uses, is stored."""
        if m.domain != "vessel_data" or m.parts or m.record_id or m.metric == "gap_cause":
            return ""
        first = m.not_stored if find(m.not_stored, e.words) else ""
        about = e.about()
        rows = m.metric == "records" and m.agg == "count" and not m.group_by
        # "how many litres" read as a count of rows; a count with conditions of its own stands
        unsure = about.get("kind") == "value" and rows and not m.filters
        asked = about.get("kind") == "not stored" or unsure
        second = self._words(about, "get", question) if asked else ""
        words = first or second
        strict = about.get("kind") == "not stored"
        if not words or (not first and _is_stored(words, m, strict)):
            return ""
        facts = f"position (where a ship is or was), {COUNTED}, {FACTS}"
        values = {"question": question.strip(), "fact": words, "facts": facts}
        try:
            d = json.loads(self.complete(self.stored, values) or "")
            stored, noun = str(d.get("stored")), str(d.get("fact") or "").strip(' ؟?.،,"«»')
        except (ValueError, AttributeError):
            stored, noun = "", ""
        # an unusable reply decides nothing: then two readings that agree stand
        if stored == "yes" or (stored != "no" and not (first and second)):
            return ""
        if _is_stored(noun, m, strict):
            return ""
        if noun and any(find(t, words_of(noun)) for n in _NAMES for t in _titled(n)):
            return words  # "name" alone would say that the ship has no name
        return noun if noun and (find(noun, e.words) or noun in REASON) else words

    def _limits(self, question: str, out: Parsed) -> Parsed:
        """ "after 2010" leaves 2010 out, "since 2010" does not: asked for every single limit."""
        m = out.meaning
        if m is None or out.source == "example" or m.domain != "vessel_data":
            return out

        def included(limit: str) -> bool | None:
            raw = self.complete(self.bound, {"question": question.strip(), "limit": limit}) or ""
            return True if '"yes"' in raw else False if '"no"' in raw else None

        for c in m.filters:
            alone = sum(x.field == c.field for x in m.filters) == 1
            if c.field == "built" and c.op in (">", ">=", "<", "<=") and alone:
                inside = included(c.value)
                if inside is not None:
                    c.op = {(">", True): ">=", ("<", True): "<="}.get(  # type: ignore[assignment]
                        (c.op[0], inside), c.op[0]
                    )
        if m.limit == 1 and m.group_by and m.agg == "count":
            raw = self.complete(self.single, {"question": question.strip(), "group": m.group_by})
            if '"all"' in (raw or ""):
                m.limit = m.order = None
        scale = DATASETS[m.dataset or "positions"].fields.get(m.metric or "")
        if (
            scale
            and m.group_by == "vessel"
            and m.limit
            and m.agg in ("min", "max")
            and (m.metric == "built" or (m.agg == "min") != (m.order == "asc"))
        ):  # the youngest ship has the highest year: easily turned around
            raw = self.complete(self.end, {"question": question.strip(), "scale": scale.en}) or ""
            if ('"highest"' in raw) != ('"lowest"' in raw):
                low = '"lowest"' in raw
                m.agg, m.order = ("min", "asc") if low else ("max", "desc")
        year = next((d for d in (m.date_from, m.date_to) if d), "")[:4]
        if (m.date_from is None) != (m.date_to is None) and not out.slots.dates and year:
            alone = year in {f"{n:g}" for n in out.slots.numbers}
            if alone and included(year) is False and m.date_from:  # after 2025
                m.date_from = f"{int(year) + 1}-01-01"
            elif alone and included(year) is False:
                m.date_to = f"{int(year) - 1}-12-31"
        day = out.slots.dates[0] if len(out.slots.dates) == 1 else None
        one_sided = (m.date_from is None) != (m.date_to is None)
        if day and one_sided and (m.date_from or m.date_to) == day[0] == day[1]:
            step = 0 if included(day[0]) is not False else 1 if m.date_from else -1
            moved = (date.fromisoformat(day[0]) + timedelta(days=step)).isoformat()
            m.date_from, m.date_to = (moved, None) if m.date_from else (None, moved)
        return out

    def _checked(
        self, out: Parsed, m: Meaning, source: str, index: EntityIndex, previous: Meaning | None
    ) -> Parsed:
        out.source = source
        out.meaning, out.known, out.unmet = check(
            m, out.slots, out.linked, index, previous, out.spoken, out.evidence
        )
        return out


# ---------------------------------------------------------------------- helpers
def _values(
    question: str,
    shown: list[Example],
    previous: Meaning | None,
    spoken: list[Spoken] | None = None,
    evidence: Evidence | None = None,
) -> dict[str, str]:
    hints = (
        "".join(f"{x}.\n  " for x in evidence.hints())
        if evidence
        else "".join(map(_hint, spoken or []))
    )
    return STATIC | {
        "examples": "\n  ".join(f"Q: {e.question}\n  JSON: {compact(e.meaning)}" for e in shown),
        "context": _context(previous) + hints,
        "question": question.strip(),
    }


def _here(column: str, options: list[str]) -> str:
    """The name that the asked table has for the column ("type" is called differently)."""
    twin = {"ship_type": "vessel_type", "vessel_type": "ship_type"}.get(column, "")
    return twin if column not in options and twin in options else column


def _titled(name: str) -> set[str]:
    """What the tables call this column, in both languages."""
    fields = (d.fields.get(name) for d in DATASETS.values())
    return {title for f in fields if f for title in (f.en, f.ar, *f.also)}


def _is_stored(fact: str, m: Meaning, strict: bool) -> bool:
    """Every word of the asked fact names a column, the table that was read, or a stored value
    that the reading already uses as a condition: then the tables do hold it. ``strict``: a value
    alone is not enough ("cargo" is a ship type, but the goods on board are not stored)."""
    words = words_of(fact)
    if not words:
        return False
    names = {t for d in DATASETS.values() for n, f in d.fields.items() if n not in _NAMES
             for t in (f.en, f.ar, *f.also)}  # fmt: skip
    if any(len(find(t, words)) == len(words) for t in names):
        return True
    if m.dataset is None or m.not_stored:
        return False
    d = DATASETS[m.dataset]
    table = [w for t in (d.en, d.ar, *d.row_en, *d.row_ar) for w in words_of(t)]
    rows = {i for w in table for i in find(w, words)}
    values = {i for c in m.filters for w in words_of(c.said) for i in find(w, words)}
    return len(rows | values) == len(words) and bool(rows or not strict)


def _heads_in(title: str, words: list[str]) -> bool:
    """A column's title, or its main noun, in the words: "by type" names the event type."""
    parts = words_of(title)
    noun = parts[0] if _ARABIC.search(title) else parts[-1]
    return bool(find(title, words) or find(noun, words))


def _hint(s: Spoken) -> str:
    """Tells the model which stored name the Arabic words may stand for."""
    homes = ", ".join(sorted({f"{f} in {d}" for d, f in s.homes}))
    return f'"{s.words}" in the question may be the stored name "{s.name}" ({homes}).\n  '


def _doubts(p: Parsed, near: list[Example]) -> list[str]:
    """Reasons not to trust a reading at once."""
    m = p.meaning
    assert m is not None
    if m.domain != "vessel_data" or m.parts:
        return []
    kinds = {
        (e.meaning.get("dataset", "positions"), e.meaning.get("metric", "records")) for e in near
    }
    out = [] if (m.dataset or "positions", m.metric) in kinds or m.record_id else ["new kind"]
    return out + (["model unsure"] if m.confidence == "low" else [])


def _same(a: Parsed, b: Parsed) -> bool:
    """Two readings ask for the same thing."""
    if a.meaning is None or b.meaning is None:
        return False
    skip = {"confidence", "compare"}
    x, y = (m.model_dump(exclude=skip) for m in (a.meaning, b.meaning))
    x["vessels"], y["vessels"] = sorted(map(norm, x["vessels"])), sorted(map(norm, y["vessels"]))
    x["filters"], y["filters"] = (
        sorted(str((c["field"], c["op"], c["value"])) for c in d["filters"]) for d in (x, y)
    )
    return bool(x == y)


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
    if d.get("parts"):
        return None  # the parts hold the names and dates of the example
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
    m: Meaning,
    slots: Slots,
    linked: Linked,
    index: EntityIndex,
    previous: Meaning | None,
    spoken: list[Spoken] | None = None,
    evidence: Evidence | None = None,
) -> tuple[Meaning, dict[str, list[Identity]], list[str]]:
    """Make the meaning agree with what is literally in the question.

    Exact things (ids, dates, record ids, linked names) are taken from the text, not from the
    LLM. What still cannot be accounted for is returned.
    """
    m = m.model_copy(deep=True)
    unmet: list[str] = []
    if m.parts:
        return m, {}, _left_out(m.parts, slots, linked)
    if m.domain != "vessel_data":
        return m, {}, []
    known: dict[str, list[Identity]] = {}
    if previous and previous.vessels and not m.vessels and not linked.mentions:
        # "And December?": only the date changed, so it is still about the same vessel.
        dates: dict[str, Any] = dict.fromkeys(("date_from", "date_to", "last_days"))
        dates["vessels"] = []
        if _bare(m.model_copy(update=dates)) == _bare(previous.model_copy(update=dates)) and (
            m.date_from,
            m.date_to,
        ) != (previous.date_from, previous.date_to):
            m.vessels = list(previous.vessels)
        elif m.missing_info == "vessel":
            m.vessels = list(previous.vessels)  # "its ...": the vessel spoken of
    if (
        previous
        and m.vessels
        and not linked.mentions
        and [norm(v) for v in m.vessels] == [norm(v) for v in previous.vessels]
        and not (slots.dates or slots.bare_months or m.date_from or m.date_to or m.last_days)
        and DATASETS[m.dataset or "positions"].time
    ):  # still about the same vessel and no other period named: the period stays too
        m.date_from, m.date_to = previous.date_from, previous.date_to
        m.last_days, m.hours, m.clock = previous.last_days, previous.hours, previous.clock
    earlier = {norm(v) for v in (previous.vessels if previous else [])}
    m = _stored_wording(m, linked, index, spoken or [])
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
    written = [v.removesuffix("'s").removesuffix("\u2019s") for v in [*m.vessels, *named]]
    written = [_name_only(v, linked) for v in written]
    mentions = [*linked.mentions, *linked.maybe]
    for v in dict.fromkeys(written):
        ids = {_key(i) for i in index.by_id.get(v, []) or index.name_matches(v)}
        hit = next(
            (
                k
                for k, x in enumerate(mentions)
                if k not in used and (norm(x.text) == norm(v) or ids & {_key(i) for i in x.matches})
            ),
            None,
        )
        if hit is not None:
            used.add(hit)
            vessels.append(mentions[hit].text)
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
        # an approximate spelling is only added when the meaning names no vessel at all, and one
        # that only sounds like the name when the question does mean a ship by it
        if in_filter or (x.how in ("fuzzy", "sound") and vessels):
            continue
        if x.how == "sound" and evidence is not None:
            label = x.matches[0].label
            if evidence.confirm(f'"{x.text}" is the name of the ship {label}') is False:
                continue
        vessels.append(x.text)
    m.vessels = _one_each(list(dict.fromkeys(vessels)), mentions)
    m = m.canonical()
    if m.vessels and m.missing_info == "vessel":
        m.missing_info = None
    for x in mentions:
        if x.matches and (x in linked.mentions or x.text in m.vessels):
            known[x.text] = x.matches

    by_day = m.group_by == "day"
    # ---- every condition is in the question, and every value of the question in a condition
    if evidence is not None and m.metric not in REGISTER:
        m, left = ground(m, evidence, previous)
        unmet += left

    years = _years(m, slots, linked)

    # ---- the table that holds what is filtered on
    fields = {c.field for c in m.filters} - {"gap_hours", "id", *RELATION_FIELDS}
    here = {f for d in {m.dataset or "positions", "tracked"} for f in DATASETS[d].fields}
    if (m.dataset or "positions") != "positions":
        here = set(DATASETS[m.dataset or "positions"].fields)
    if fields - here and m.metric not in REGISTER:
        homes = [n for n, d in DATASETS.items() if fields <= set(d.fields)]
        if len(homes) == 1 and (m.agg == "count" or m.metric in DATASETS[homes[0]].fields):
            m.dataset = homes[0]
            if m.metric not in DATASETS[homes[0]].fields and m.metric != "vessels":
                m.metric = "records"
            m = m.canonical()

    # ---- today, yesterday, the last 24 hours: counted from the newest time in the data
    written_date = bool(slots.dates or slots.bare_months or years)
    ticked = False
    if evidence is not None and not written_date and m.metric not in REGISTER and index.until:
        clock = evidence.clock()
        lengths = [set(words_of(c.said)) for c in m.filters if c.field == "gap_hours"]
        quoted = set(words_of(evidence.clock_words()))
        if clock[0] == "last" and any(quoted <= x for x in lengths):
            clock = ("", 0, "")  # "silent for longer than 12 hours" is the length of the gap
        # Arabic "في اليوم" can be "on this day" and "per day": when two readings differ, ask
        arabic = bool(_ARABIC.search(linked.masked))
        evidence.today_or_each |= by_day and clock[0] == "today" and arabic
        if evidence.today_or_each:
            unmet.append(TODAY_OR_EACH)
        ticked = _tick(m, clock, index.until)
        if by_day and clock[0] in ("today", "yesterday"):
            m.group_by = None  # it is one day

    # ---- a date that is not in the question
    if not ticked and not (slots.dates or slots.bare_months or years):
        here_now = DATASETS[m.dataset or "positions"].fields.items()
        time_fields = {"time"} | {f for f, x in here_now if x.type == "time"}
        made_up = [c for c in m.filters if c.field in time_fields]
        if made_up and not m.last_days:
            unmet.append("the question contains no date, but the JSON has one")
            m.filters = [c for c in m.filters if c not in made_up]

    # ---- filters that repeat a vessel, a date or the table's own subject
    m.filters = [
        c
        for c in m.filters
        if not (c.field in ("mmsi", "imo", "name", "ship") and _repeats(c.value, m.vessels, index))
        and norm(c.value) not in {norm(v) for v in m.vessels}
        and not (c.field == "id" and slots.records)
        and not (c.field in ("time", "last_seen", "first_seen") and slots.dates)
    ]

    # ---- time
    inherited = ticked or (
        previous and (m.date_from, m.date_to) == (previous.date_from, previous.date_to)
    )
    if slots.period:
        a, b = slots.period
        if len(slots.dates) == 1 and a == b and bool(m.date_from) != bool(m.date_to):
            m.date_from, m.date_to = (a, None) if m.date_from else (None, b)
        else:
            m.date_from, m.date_to = a, b
        m.last_days = None
    elif years:
        m.last_days = None
    elif (m.date_from or m.date_to) and not inherited and not slots.bare_months:
        if evidence is None or evidence.confirm("limited to a certain date or period") is not False:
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

    # ---- a yes/no column can only be yes or no
    for c in list(m.filters):
        f = DATASETS[m.dataset or "positions"].fields.get(c.field)
        if f and f.type == "flag" and c.value.strip().lower() not in _YES_NO:
            unmet.append(f"{c.field} takes yes or no, not {c.value}")

    # ---- a country code that does not exist: take the country the question names
    for c in m.filters if evidence is None else []:
        if c.field == "flag" and not is_country(c.value):
            text = f" {norm(slots.residual)} "
            named_here = [
                code
                for code, names in COUNTRIES.items()
                if any(f" {norm(n)} " in text for n in names)
            ]
            if len(named_here) == 1:
                c.value = named_here[0]

    # ---- places, navies, flags and ports written as they are stored
    in_question = _stored_names(linked.masked, index)
    for s in spoken or []:
        if s.sure:
            in_question.setdefault(s.name, set(s.homes))
    for value, columns_of in in_question.items() if evidence is None else ():
        said = [t for c in m.filters for t in (c.value, _label(m, c.field), *_country(c))]
        if any(norm(value) in norm(t) for t in said):
            continue
        columns = DATASETS[m.dataset or "positions"].fields
        usable = [f for d, f in columns_of if d == m.dataset] or [
            f for f in sorted({f for _, f in columns_of}) if f in columns
        ]
        if len(usable) == 1 and m.metric not in REGISTER:
            m.filters.append(Condition(field=usable[0], value=value))
        else:
            names = " or ".join(sorted({f for _, f in columns_of}))
            unmet.append(f"{value} ({names}) in the question is not used")

    if m.metric in REGISTER:  # whole-register answers cannot be narrowed
        unmet += [f"{c.field} {c.op} {c.value} cannot be applied to {m.metric}" for c in m.filters]
        if m.date_from or m.date_to:
            unmet.append(f"the date cannot be applied to {m.metric}")

    # ---- numbers
    pool = [float(m.limit or 0), float(m.last_days or 0), float(m.page or 0), float(m.hours or 0)]
    pool += [m.having.value] if m.having else []
    for c in m.filters:
        with contextlib.suppress(ValueError):
            pool.append(float(c.value))
    words = " ".join(m.vessels + [c.value for c in m.filters]).translate(DIGITS)
    for n in linked.numbers:
        same = any(abs(p - k * n) < 1e-9 for p in pool for k in (1, 24, 7, 30))
        if n not in years and not same and f"{n:g}" not in words.split() and n != len(m.vessels):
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
    # ---- "how often were destroyers seen", split by the type: there is only one line
    only = [c for c in m.filters if c.field == m.group_by]
    if m.agg == "count" and m.group_by != "vessel" and len(only) == 1 and only[0].op == "=":
        m.group_by = m.order = m.limit = m.having = None
    return m.canonical(), known, unmet


def _tick(m: Meaning, clock: tuple[str, int, str], until: datetime) -> bool:
    """Write "today" or "the last 24 hours" into ``m`` as dates; False when nothing is said."""
    when, n, unit = clock
    if not when:
        return False
    m.clock = when
    if when == "now":  # the present state, or the newest record: nothing to limit
        m.date_from = m.date_to = m.last_days = None
        m.filters = [c for c in m.filters if not _made_up_time(c, m)]
        return True
    day = until.date()
    a, b = {
        "today": (day, day),
        "yesterday": (day - timedelta(days=1), day - timedelta(days=1)),
        "since_yesterday": (day - timedelta(days=1), day),
        "this_month": (day.replace(day=1), day),
        "this_year": (day.replace(month=1, day=1), day),
    }.get(when, (None, None))
    if a and b:  # "due today": the date belongs to the column that the condition is about
        due = [c for c in m.filters if _made_up_time(c, m) and c.field not in _CLOCKS]
        for c in due:
            c.op, c.value = "=" if a == b else ">=", (b if a == b else a).isoformat()
        if due:
            a = b = None
    m.filters = [c for c in m.filters if not (_made_up_time(c, m) and c.field in _CLOCKS)]
    m.last_days = m.hours = None
    if when == "last" and unit == "hour":
        m.hours = n
    elif when in ("last", "this_week"):
        m.last_days = {"day": 1, "month": 30}.get(unit, 7) * max(n, 1)
    m.date_from, m.date_to = (d.isoformat() if d else None for d in (a, b))
    return True


TODAY_OR_EACH = "today or for each day"
#: columns that say when a row was observed
_CLOCKS = ("time", "first_seen", "last_seen")


def _made_up_time(c: Condition, m: Meaning) -> bool:
    f = DATASETS[m.dataset or "positions"].fields.get(c.field)
    return c.field in _CLOCKS or bool(f and f.type == "time")


def _years(m: Meaning, slots: Slots, linked: Linked) -> list[float]:
    """Years written alone ("in 2026") that are the period, which is then written into ``m``.

    A year that a condition uses (built in 2010) is none of them, and "more than 2000 reports"
    stays a count; exactly 2026 of something for each group is never meant."""
    if slots.dates or slots.bare_months or not DATASETS[m.dataset or "positions"].time:
        return []
    written = [n for n in linked.numbers if n.is_integer() and 1950 <= n <= 2100]
    used = {c.value.strip() for c in m.filters}
    h = m.having
    if h and h.value in written:
        if h.op != "=":
            return []
        m.having = h = None
    ys = sorted(n for n in written if f"{n:g}" not in used and n not in (m.limit, m.last_days))
    dated = {d[:4] for d in (m.date_from, m.date_to) if d}
    if not ys or (m.dataset == "tracked" and not dated):  # there a year is the year built
        return []
    one_sided = bool(m.date_from) != bool(m.date_to) and len(ys) == 1
    if not (one_sided and m.date_to):
        m.date_from = f"{ys[0]:.0f}-01-01"
    if not (one_sided and not m.date_to):
        m.date_to = f"{ys[-1]:.0f}-12-31"
    return ys


def _bare(m: Meaning) -> Meaning:
    """Without the quoted words, to compare what is asked."""
    m = m.model_copy(deep=True)
    for c in m.filters:
        c.said, c.inherited = "", False
    if m.having:
        m.having.said = ""
    return m


def _left_out(parts: list[str], slots: Slots, linked: Linked) -> list[str]:
    """Vessels, dates and numbers of the question that no part mentions."""
    text = " ".join(parts)
    inside = extract(text)
    words = f" {norm(text.translate(DIGITS))} "
    out = [f"the parts leave out {x.text}" for x in linked.mentions if norm(x.text) not in words]
    if slots.dates and slots.period != inside.period:
        out.append("the parts leave out the date")
    known = {n for x in linked.mentions for n in extract(x.text).numbers}
    out += [
        f"the number {n:g} in the question is not used"
        for n in linked.numbers
        if n not in known and f" {n:g} " not in words
    ]
    return out


def _name_only(v: str, linked: Linked) -> str:
    """ "AMAL 7 شنو" -> "AMAL 7": Arabic words around a linked Latin name are not part of it."""
    words = v.split()
    latin = [w for w in words if not _ARABIC.search(w)]
    if len(latin) == len(words):
        return v
    letters = any(ch.isalpha() for w in latin for ch in w)  # "أمل 7": the 7 is not a name
    if letters and latin == words[words.index(latin[0]) :][: len(latin)]:
        return " ".join(latin).strip(" ?!.,")
    for x in linked.mentions:
        # an Arabic spelling with one more word: the linker compared both and left the word out
        if x.how == "sound" and f" {norm(x.text)} " in f" {norm(v)} ":
            return x.text
    return v


def _stored_wording(
    m: Meaning, linked: Linked, index: EntityIndex, spoken: list[Spoken]
) -> Meaning:
    """Stored names are values, not vessels; the name of a column means each of its values."""
    ships = {norm(x.text) for x in linked.mentions}
    known = stored(index)
    heard = {norm(w): s.name for s in spoken for w in (s.words, *s.words.split())}
    m.vessels = [
        v for v in m.vessels if norm(v) in ships or not (norm(v) in known or norm(v) in heard)
    ]
    columns = DATASETS[m.dataset or "positions"].fields
    keep = []
    for c in m.filters:
        f = columns.get(c.field)
        if f is None or f.type not in ("text", "flag"):
            keep.append(c)
            continue
        c.value = heard.get(norm(c.value), c.value)
        # "ship = Azure Coast Guard", "bound for Egypt = Mersin": a name in the wrong column
        name, homes = known.get(norm(c.value), ("", set()))
        right = {x for d, x in homes if d == m.dataset}
        if len(right) == 1 and c.field not in right and norm(c.value) not in ships:
            c.field, c.value, c.op = right.pop(), name, "="
            f = columns[c.field]
        itself = {norm(n) for n in (c.field, f.en, f.ar, f.ar.removeprefix("ال"))}
        if norm(c.value) in itself and norm(c.value) not in known and c.field in GROUPS:
            m.group_by = m.group_by or c.field
        else:
            keep.append(c)
    m.filters = keep
    return m.canonical()


def _stored_names(text: str, index: EntityIndex) -> dict[str, set[tuple[str, str]]]:
    """Stored proper names standing in the question -> the (dataset, field) that hold them."""
    words = f" {norm(text)} "
    found = {n: x for n, x in stored(index).items() if f" {n} " in words}
    # "Suez Canal" also contains a stored "Suez": only the longest name counts
    return dict(got for n, got in found.items() if not any(n != o and n in o for o in found))


def _label(m: Meaning, name: str) -> str:
    f = DATASETS[m.dataset or "positions"].fields.get(name)
    return f"{f.en} {f.ar}" if f else ""


def _country(c: Condition) -> tuple[str, ...]:
    return COUNTRIES.get(c.value.upper(), ()) if c.field == "flag" else ()


def _key(i: Identity) -> str:
    return i.mmsi or i.imo or norm(i.name or "")


def _one_each(vessels: list[str], mentions: list[Mention]) -> list[str]:
    """ "GULF HERON (MMSI 622110001)" is one ship: the number says which of the name's ships."""
    ids = {x.text: {_key(i) for i in x.matches} for x in mentions}
    numbers = [x for x in mentions if x.how == "id" and x.text in vessels]
    again = {v for v in vessels for n in numbers if v != n.text and ids[n.text] & ids.get(v, set())}
    return [v for v in vessels if v not in again]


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
