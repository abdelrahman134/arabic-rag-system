"""Every condition must be in the question, and every value the question names in a condition.

The model quotes the words of each condition (``from``). Code looks for these words, for the
value itself (:mod:`app.understanding.values`) and for the numbers. A condition without words is
removed. A stored value that the question names and no condition uses is reported, so that the
question is read again or the user is asked about exactly these words.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from app.understanding.entities import Linked, norm, ordinary
from app.understanding.layer import DATASETS, UNITS, Field
from app.understanding.meaning import GROUPS, ONE_ROW_PER_VESSEL, Condition, Meaning
from app.understanding.names import Spoken
from app.understanding.register import REGISTER
from app.understanding.relations import RELATION_FIELDS
from app.understanding.slots import DIGITS, Slots, numbers_said
from app.understanding.values import Link, ValueIndex, find, words_of

#: is this condition stated in the question? None: the model gave no answer
Confirm = Callable[[str], bool | None]
#: columns that name a vessel: the vessel linker decides about them
_IDENTITY = {"mmsi", "imo", "name", "ship", "callsign", "hull", "id"}
#: units a number can be converted by (days -> hours, weeks -> days, ...)
_SCALES = (1, 24, 7, 30, 1000)


@dataclass
class Evidence:
    """What the question says, for the checks."""

    words: list[str]
    links: list[Link]
    numbers: set[float]
    index: ValueIndex
    confirm: Confirm = lambda _: None
    about: Callable[[], dict[str, Any]] = dict  # what the question asks for (one combined check)
    whose: Callable[[str], str] = lambda _: ""  # "ours", "others" or "unsaid" ships
    per: Callable[..., str] = lambda *_: ""  # what the result is split by; or "nothing"
    split: Callable[[list[str]], str] = lambda _: ""  # the same, asked alone (tie-break)
    counted: Callable[[list[str]], str] = lambda _: ""  # rows, ships, names or one of the columns
    without: Callable[[str], bool] = lambda _: False  # is this value excluded?
    clock: Callable[[], tuple[str, int, str]] = lambda: ("", 0, "")  # today, last 24 hour ...
    clock_words: Callable[[], str] = lambda: ""  # the words that say it
    today_or_each: bool = False  # one reading said "for each day", another "today"
    used: set[int] = field(default_factory=set)  # words that a condition accounts for

    def hints(self) -> list[str]:
        """Lines for the prompt: which words name which stored value."""
        out = []
        for x in self.links:
            homes = sorted({(f, d) for d, f, _ in x.homes})
            where: dict[str, list[str]] = {}
            for f, d in homes:
                where.setdefault(f, []).append(d)
            text = "; ".join(f"{f} in {', '.join(ds)}" for f, ds in where.items())
            may = "is" if x.sure else "may be"
            out.append(f'"{x.words.lower()}" {may} the stored value "{_shown(x)}" ({text})')
        return out


def _shown(x: Link) -> str:
    return x.label


def gather(
    slots: Slots,
    linked: Linked,
    spoken: Iterable[Spoken],
    index: ValueIndex,
    confirm: Confirm | None = None,
) -> Evidence:
    """Words, linked values and numbers of a question."""
    words = words_of(slots.residual)
    ships: set[int] = set()
    for m in linked.mentions:
        name = words_of(m.text)
        for i in range(len(words) - len(name) + 1):
            if name and words[i : i + len(name)] == name:
                ships |= set(range(i, i + len(name)))
    links = index.link(slots.residual, ships)
    taken = ships | {i for x in links for i in range(x.start, x.end)}
    for s in spoken:  # a name written in Arabic that the forms do not have
        at = find(s.words, words)
        if at and not at & taken:
            homes = frozenset((d, f, s.name) for d, f in s.homes)
            links.append(Link(s.words, min(at), max(at) + 1, s.name, "place", homes, s.sure))
    out = Evidence(words, sorted(links, key=lambda x: x.start), numbers_said(slots.residual), index)
    out.used |= ships
    if confirm:
        out.confirm = confirm
    return out


def said_number(value: float, e: Evidence) -> bool:
    return any(abs(value - k * n) < 1e-6 for n in e.numbers for k in _SCALES)


def ground(m: Meaning, e: Evidence, previous: Meaning | None) -> tuple[Meaning, list[str]]:
    """The meaning without conditions that the question does not state, and what is left over."""
    m = grouped(_whose(_table(_titled_measure(m, e), e), e, previous), e, previous)
    columns = DATASETS[m.dataset or "positions"].fields
    before = {(c.field, norm(c.value)) for c in (previous.filters if previous else [])}
    for c in m.filters:  # "built before 2000" quoted, and the number left out
        amounts = numbers_said(c.said.translate(DIGITS)) if find(c.said, e.words) else set()
        if c.op not in ("=", "!=") and not c.value.strip() and c.field != "gap_hours":
            c.value = f"{amounts.pop():g}" if len(amounts) == 1 else ""
    for c in m.filters:  # "non-tracked ships bound for Egypt": the "non" belongs elsewhere
        if c.op == "!=" and (c.field, norm(c.value)) not in before:
            c.op = "!=" if e.without(c.said or c.value) else "="
    kept: list[Condition] = []
    open_: list[Condition] = []
    lost: list[tuple[Condition, set[int]]] = []
    free = list(e.links)
    e.used = set(e.used)
    for c in m.filters:
        f = columns.get(c.field)
        at = find(c.said.translate(DIGITS), e.words)
        table = next((x for x in free if _of_table(x, c, m, e)), None)
        if table is not None:  # "warships" among the sightings of warships
            free.remove(table)
            e.used |= set(range(table.start, table.end))
            continue
        if (c.field, norm(c.value)) in before:
            c.inherited = not at
            ok = True
        elif c.field == "name":  # "non-tracked ships" is no ship called "tracked"
            ok = e.confirm(f"the ship is called {c.value}") is not False
        elif c.field in _IDENTITY and c.field != "hull":
            ok = True
        elif (
            c.field in RELATION_FIELDS
            or c.field == "gap_hours"
            or (f and f.type in ("number", "integer"))
        ):
            ok = _numeric(c.value, e) or (bool(at) and _some(c, f, e))
            if not ok and at:
                lost.append((c, at))
        elif f and f.type == "time":
            ok = True  # dates are checked against the dates of the question
        elif f and f.type == "flag":
            twin = any(
                o is not c and o.said == c.said
                for o in m.filters
                if o.field in columns and columns[o.field].type == "flag"
            )  # one phrase was read as two conditions: each must be stated
            ok = e.confirm(f.question) is not False if twin and at else _yes_no(c, f, at, e)
            for x in e.links:  # "bound for Suez" says more than "bound for Egypt"
                if x.sure and x.homes and norm(x.label) not in norm(f.en):
                    at -= set(range(x.start, x.end))
        else:
            c.op = c.op if c.op in ("=", "!=") else "="  # words have no more and less
            hit = next((x for x in free if _is(x, c, e)), None)
            if hit is None:  # "a critical event" written as an event type
                hit = next((x for x in free if x.sure and x.start in at and _moves(x, c, m)), None)
                hit = hit or next((x for x in free if _agrees(x, c, m)), None)
                c.field = _column(hit, m.dataset) if hit else c.field
            if hit is not None:
                free.remove(hit)
                _take(c, hit, m)
                at |= set(range(hit.start, hit.end))
                ok = True
                kept += _beside(c, at, free, m)
            else:
                at |= find(c.value, e.words)
                ok = bool(find(c.value, e.words))
                if ok and f and _names_table(find(c.value, e.words), m, e):
                    e.used |= at
                    continue  # "naval ships" among the sightings of naval ships
                if ok and f and f.values:
                    ok = False  # "info on the events": the word of a code, not said as one
                if not ok:
                    open_.append(c)
                    kept.append(c)
                    continue
        if ok:
            kept.append(c)
            e.used |= at
    misread = [
        f'the condition on {c.field} ("{c.said}") has no value'
        for c in m.filters
        if c.op not in ("=", "!=") and not c.value.strip()
    ] + [
        f'"{c.said}" in the question was read as {c.field} {c.op} {c.value}'
        for c, at in lost
        if not at <= e.used and len(at) < len(e.words) and not _names_table(at, m, e)
    ]
    for c in open_:  # the wrong value of the right column, or a condition out of thin air
        hit = next((x for x in free if x.sure and any(f == c.field for _, f, _ in x.homes)), None)
        if hit is not None:
            free.remove(hit)
            _take(c, hit, m)
            e.used |= set(range(hit.start, hit.end))
            continue
        at = find(c.said.translate(DIGITS), e.words)
        label = columns[c.field].en if c.field in columns else c.field
        if at and _names_table(at, m, e):  # "warships" among the sightings of warships
            kept.remove(c)
            e.used |= at
            continue
        if at and e.confirm(f"{label} {c.op} {c.value}"):
            e.used |= at
            continue
        kept.remove(c)
        if norm(c.value) in ("ANY", "ALL", ""):
            continue  # "any event": every value will do
        if at <= e.used and _half_read(c, at, kept, e):
            misread.append(f'"{c.said}" in the question names more than one {label}')
        whole = at == set(range(len(e.words)))
        if at and not at <= e.used and not whole and not _names_table(at, m, e):
            misread.append(f'"{c.said}" in the question was read as {c.field} {c.op} {c.value}')
    m.filters = kept
    return _amounts(m, e, previous), misread + left_over(m, e, free)


def _half_read(c: Condition, at: set[int], kept: list[Condition], e: Evidence) -> bool:
    """ "corvettes or cutters", quoted for two values of one column: only one of them is known."""
    twin = any(o.field == c.field and norm(o.said) == norm(c.said) for o in kept)
    known = {i for x in e.links for i in range(x.start, x.end)}
    return twin and any(len(e.words[i]) > 3 for i in at - known)


def _beside(c: Condition, at: set[int], free: list[Link], m: Meaning) -> list[Condition]:
    """ "in Aqaba and Djibouti" quoted for one condition: the other values of the same column."""
    out = []
    for x in [x for x in free if x.sure and set(range(x.start, x.end)) <= at]:
        stored = [s for d, f, s in sorted(x.homes) if (d, f) == (m.dataset, c.field)]
        if stored and stored[0] != c.value and not any(_says(o, x) for o in m.filters):
            free.remove(x)
            out.append(Condition(field=c.field, op=c.op, value=stored[0], said=c.said))
    return out


def _says(c: Condition, x: Link) -> bool:
    return any(f == c.field for _, f, _ in x.homes) and x.says(c.field, c.value)


def _names_table(at: set[int], m: Meaning, e: Evidence) -> bool:
    """ "in the event log": the words are about the table itself and state no condition."""
    d = DATASETS[m.dataset or "positions"]
    about = norm(" ".join((d.en, d.ar, *d.row_en, *d.row_ar, d.description, d.definition)))
    long_ = [e.words[i].removeprefix("ال") for i in at if len(e.words[i]) > 3]
    # "لسفن": with a preposition written on the word
    forms = [{w, w[1:]} if w[0] in "لبوفك" else {w} for w in long_]
    return bool(long_) and all(any(f" {w}" in f" {about}" for w in ws) for ws in forms)


def _column(x: Link, dataset: str | None) -> str:
    """The one column of the table that holds the value; "" when there are none or several."""
    here = {f for d, f, _ in x.homes if d == (dataset or "positions")}
    if "destination" in here:
        here.discard("dest_port")
    return here.pop() if len(here) == 1 else ""


def _moves(x: Link, c: Condition, m: Meaning) -> bool:
    """The words of ``c`` name a value that only another column of the table holds."""
    return c.field not in x.fields and bool(_column(x, m.dataset))


def _numeric(value: str, e: Evidence) -> bool:
    try:
        return said_number(float(value.replace(",", "").split()[0]), e)
    except (ValueError, IndexError):
        return False


def _yes_no(c: Condition, f: Field, at: set[int], e: Evidence) -> bool:
    """ "bound for Egypt": the place in the label is in the quoted words, or the model agrees."""
    no = c.value.strip().lower() in ("0", "no", "false", "لا")
    if no and at and not e.without(c.said):  # the "non" of "non-tracked ships in the EEZ"
        c.value, no = "1", False
    places = [x for x in e.links if set(range(x.start, x.end)) <= at]
    if any(norm(x.label) in norm(f.en) or c.field in x.fields for x in places):
        return True
    return e.confirm(("not " if no else "") + f.question) is not False


def _some(c: Condition, f: Field | None, e: Evidence) -> bool:
    """ "ships with AIS gaps" as "gap > 0": there are some, which needs no number."""
    try:
        zero = float(c.value) == 0 and c.op in (">", ">=")
    except ValueError:
        return False
    return zero and e.confirm(f.en if f else "a gap in the AIS signal") is True


def _is(x: Link, c: Condition, e: Evidence) -> bool:
    if not any(f == c.field for _, f, _ in x.homes) and x.homes:
        return False
    return x.says(c.field, c.value) or any(
        y.label == x.label and y.group == x.group for y in e.index.link(c.value)
    )


def _agrees(x: Link, c: Condition, m: Meaning) -> bool:
    """A weak word ("حدث معلومات") that the reading took for the same value, in another column."""
    here = any(d == m.dataset for d, _, _ in x.homes)
    return here and not x.sure and norm(c.value) == norm(x.label)


def _of_table(x: Link, c: Condition, m: Meaning, e: Evidence) -> bool:
    """The value is a word for what the table is about, and no value that the table holds."""
    held = any(d == m.dataset for d, _, _ in x.homes)
    return (
        not held and norm(c.value) == norm(x.label) and _names_table({*range(x.start, x.end)}, m, e)
    )


def _take(c: Condition, x: Link, m: Meaning) -> None:
    """Write the value as the table stores it."""
    stored = sorted((d != m.dataset, s) for d, f, s in x.homes if f == c.field)
    c.value = stored[0][1] if stored else x.label
    c.said = c.said or x.words.lower()


def _titles(f: Field) -> tuple[str, ...]:
    return (f.en, f.ar, *f.also)


def _titled_measure(m: Meaning, e: Evidence) -> Meaning:
    """ "gross tonnage" is written in the question: the result is not the deadweight."""
    fields = DATASETS[m.dataset or "positions"].fields
    own = fields.get(m.metric or "")
    if own is None or own.type not in ("number", "integer"):
        return m

    def named(f: Field) -> bool:
        return any(find(title, e.words) for title in _titles(f))

    used = {c.field for c in m.filters}
    numbers = {n: f for n, f in fields.items() if f.type in ("number", "integer")}
    others = [n for n, f in numbers.items() if n not in used and named(f)]
    if not named(own) and len(others) == 1:
        m.metric = others[0]
    return m


def _own_values(m: Meaning, e: Evidence) -> list[Link]:
    """The values that say something about the table. The Egypt in "inside Egypt's EEZ" is part
    of a yes/no condition, not a flag that only one table holds."""
    fields = {n: f for d in DATASETS.values() for n, f in d.fields.items() if f.type == "flag"}
    inside: set[int] = set()
    for c in m.filters:
        if c.field in fields:
            label = norm(fields[c.field].en)
            for x in e.links:
                if norm(x.label) in label and set(range(x.start, x.end)) <= find(c.said, e.words):
                    inside.add(x.start)
    return [x for x in e.links if x.sure and x.homes and x.start not in inside]


def _names_of(dataset: str) -> list[str]:
    """What the definitions call a table: "the other ships in the area (area contacts)"."""
    d = DATASETS[dataset]
    return [t.strip() for t in re.split(r"[()]", d.en) if t.strip()] + [d.ar]


def _table(m: Meaning, e: Evidence) -> Meaning:
    """A value that only one table holds is strong evidence for that table."""
    sure = _own_values(m, e)
    ds = m.dataset or "positions"
    if not sure or m.record_id or m.vessels:
        return m
    common = set.intersection(*(x.datasets for x in sure))
    here = {ds, "tracked"} if ds == "positions" else {ds}
    if len(common) != 1 or common & here:
        return m
    home = common.pop()
    fields = DATASETS[home].fields
    if m.metric in ("records", "vessels", "details", None) or m.metric in fields:
        m.dataset = home
        if m.group_by and m.group_by not in ("vessel", "day", "month", *fields):
            m.dataset = ds
    return m.canonical()


def _whose(m: Meaning, e: Evidence, previous: Meaning | None) -> Meaning:
    """Our tracked ships or the others in the area: decided by the wording, not by habit."""
    ds = m.dataset or "positions"
    other = {"tracked": "contacts", "contacts": "tracked", "positions": "contacts"}.get(ds)
    if ds == "positions" and (m.metric in ("records", "gap") or m.date_from or m.date_to):
        return m
    if other is None or m.vessels or m.record_id or (previous and previous.dataset == ds):
        return m
    sure = _own_values(m, e)
    if sure and other not in set.intersection(*(x.datasets for x in sure)):
        return m
    needs = {c.field for c in m.filters} | {m.metric or "records", m.group_by or "vessel"}
    fields = set(DATASETS[other].fields) | {"records", "vessels", "details", "vessel"}
    same_column = {"ship_type", "vessel_type"}
    if needs - fields - same_column:
        return m
    if other == "tracked" and m.metric in DATASETS["positions"].fields and m.filters:
        return m  # the speed of a tracked ship is in its positions, which hold no flag or type
    here = set(DATASETS[ds].fields) | {"records", "vessels", "details", "vessel", *RELATION_FIELDS}
    only_there = ds == "positions" and bool(needs - here - {"position", "distance", "gap", "time"})
    said = (
        "others"
        if only_there and m.metric in DATASETS[other].fields
        else "others"
        if any(find(title, e.words) for title in _names_of(ds) if ds == "contacts")
        else e.whose(" ".join(c.said for c in m.filters))
    )
    if (said == "others" and ds != "contacts") or (said in ("ours", "unsaid") and ds == "contacts"):
        m.dataset = other
        return m.canonical()
    return m


def grouped(m: Meaning, e: Evidence, previous: Meaning | None) -> Meaning:
    """A result is split into groups only when the question asks for it, and by what it asks."""
    by = m.group_by
    rows = m.agg == "count" and m.metric in ("records", "vessels")
    if m.record_id or (by and previous and previous.group_by == by):
        return m
    if not by:
        return _split(_what(m, e), e) if rows and not m.vessels and not previous else m
    if m.agg not in ("count", "different", "sum", "avg", "median", "min", "max"):
        return m
    if len(m.vessels) > 1 and sum(c.field == by and c.op == "=" for c in m.filters) > 1:
        # "warnings or alarms of A and of B": one number for each ship, not for each condition
        if e.per(["vessel", by], " ".join(c.said for c in m.filters)) != by:
            m.group_by = m.order = m.limit = None
        return m.canonical()
    if len(m.vessels) > 1 and by not in ("vessel", "day", "month"):
        # "warnings and alarms, for each of A and B", split by severity: the ships are the split
        if e.per(["vessel", by], "", by) in ("vessel", "nothing"):
            m.group_by = m.order = m.limit = None
        return m.canonical()
    if m.vessels and by not in ("day", "month"):
        return m
    if m.limit and (by != "vessel" or m.agg in ("min", "max")):
        return m  # "the busiest day": another check decides about one or all
    fields = DATASETS[m.dataset or "positions"].fields
    options = ["vessel", "day", "month", *(g for g in GROUPS if g in fields)]
    taken = " ".join(c.said for c in m.filters)
    said = e.per(options, taken, by)
    if said == "nothing" and e.split(options) in (by, ""):
        said = by  # two of three readings found this split; another split does not count for it
    if rows and said != "vessel" and not m.limit and e.counted([]) == "names":
        one = [c for c in m.filters if c.field == said and c.op == "="]
        said = said if said in options and not one else "vessel"  # "the ships with a Greek flag"
    if sum(c.field == said and c.op == "=" for c in m.filters) > 1:
        # "by navy, for Aqaba and Djibouti": the two places are conditions; is there a split too?
        again = e.per([o for o in options if o != said], taken)
        rest = [w for w in e.words if w not in words_of(taken)]
        named = by in fields and any(find(t, rest) for t in _titles(fields[by]))
        said = by if again == "nothing" and by != said and named else again or said
    if said in options:
        m.group_by = said
        ships = m.metric == "vessels" or (rows and m.dataset in ONE_ROW_PER_VESSEL)
        unique = ships and not m.vessels and said in fields
        if unique and e.counted([g for g in GROUPS if g in fields]) == said:
            m.metric, m.agg = said, "different"  # "the unique places"
            m.group_by = m.having = None
    elif said == "nothing":
        if rows and sum(c.field == by and c.op == "=" for c in m.filters) > 1:
            return m  # "A or B": both are shown, with their sum
        limit = _of_rows(m, e)
        m.filters += [limit] if limit else []  # "less than 5 knots" is about each report
        m.group_by = m.order = m.limit = m.having = None
        if rows and not m.vessels:
            m = _what(m, e)
    return m.canonical()


def _split(m: Meaning, e: Evidence) -> Meaning:
    """A split that the question asks for and the reading left out ("... for every port")."""
    if m.group_by or m.agg != "count" or m.metric not in ("records", "vessels"):
        return m
    if str(e.about().get("per") or "nothing") in ("nothing", "vessel"):
        return m
    fields = DATASETS[m.dataset or "positions"].fields
    said = e.per([g for g in GROUPS if g in fields], " ".join(c.said for c in m.filters))
    if said in fields and not any(c.field == said and c.op == "=" for c in m.filters):
        m.group_by = said
    return m.canonical()


def _of_rows(m: Meaning, e: Evidence) -> Condition | None:
    """A limit written on the result that belongs to a number column of the table."""
    h = m.having
    if h is None or not said_number(h.value, e):
        return None
    turned: dict[str, Any] = {">": "<", "<": ">", ">=": "<=", "<=": ">="}
    for op in (h.op, turned.get(h.op)):
        home = _measure(f"{op} {h.value:g}", h.said, m, e) if op else ""
        if home:
            return Condition(field=home, op=op, value=f"{h.value:g}", said=h.said)
    return None


def _what(m: Meaning, e: Evidence) -> Meaning:
    """ "How many ships", "which ships" and "how many different navies" are three questions."""
    fields = DATASETS[m.dataset or "positions"].fields
    what = e.counted([g for g in GROUPS if g in fields])
    different = what in fields and m.dataset in ONE_ROW_PER_VESSEL
    if m.metric == "records" and not m.group_by and what != "names" and not different:
        return m  # rows of a table stay rows
    if what in fields:
        m.metric, m.agg = what, "different"
    elif what == "names":
        m.metric, m.group_by = "records", "vessel"
    elif what == "ships":
        m.metric = "vessels"
    return m.canonical()


def _amounts(m: Meaning, e: Evidence, previous: Meaning | None) -> Meaning:
    """``limit`` and ``having``: the number must be in the question."""
    h = m.having
    elsewhere = m.agg != "count" or not m.group_by or m.metric not in ("records", "vessels")
    if h and elsewhere and said_number(h.value, e):
        home = _measure(f"{h.op} {h.value:g}", h.said, m, e)
        if home:  # "built before 2000" is about the ships, not about the result
            m.filters.append(Condition(field=home, op=h.op, value=f"{h.value:g}", said=h.said))
            m.having = h = None
    if h and not (
        said_number(h.value, e) and (not h.said or find(h.said.translate(DIGITS), e.words))
    ):
        m.having = h = None
    if h and m.dataset == "contacts" and m.metric in ("records", "vessels"):
        # one row for each ship: how often it was seen is a column of its own
        m.filters.append(
            Condition(field="observations", op=h.op, value=f"{h.value:g}", said=h.said)
        )
        m.having, m.group_by = None, "vessel"
    old = previous.limit if previous else None
    if m.limit and m.limit > 1 and m.limit != old and not said_number(m.limit, e):
        m.limit = None
    return _bounds(m, e)


def _bounds(m: Meaning, e: Evidence) -> Meaning:
    """ "سرعته فوق 15 عقدة": a number that no condition uses, and whose column or unit the
    question names, is a limit on that column when the model confirms one direction only."""
    if m.having or m.metric in REGISTER:
        return m
    done = {float(m.limit or 0), float(m.last_days or 0)}
    for c in m.filters:
        done |= numbers_said(c.value)
    fields = DATASETS[m.dataset or "positions"].fields
    for n in sorted(e.numbers - done):
        if n.is_integer() and 1950 <= n <= 2100:
            continue  # a year
        for name, f in fields.items():
            number = f.type in ("number", "integer") and name not in ("lat", "lon", *_IDENTITY)
            if not number or any(c.field == name for c in m.filters):
                continue
            if not any(find(t, e.words) for t in (*_titles(f), *UNITS.get(f.unit, ())) if t):
                continue
            unit = f"{n:g} {f.unit}".strip()
            more, less = (e.confirm(f"{f.en} {w} than {unit}") for w in ("more", "less"))
            if bool(more) != bool(less):
                op: Any = ">" if more else "<"
                m.filters.append(Condition(field=name, op=op, value=f"{n:g}", said=f"{n:g}"))
                break
    return m


def _measure(limit: str, said: str, m: Meaning, e: Evidence) -> str:
    """The number column that a limit of the question belongs to; "" when none fits."""
    if not find(said.translate(DIGITS), e.words):
        return ""
    for name, f in DATASETS[m.dataset or "positions"].fields.items():
        number = f.type in ("number", "integer") and name not in ("lat", "lon", *_IDENTITY)
        if number and e.confirm(f"{f.en} {limit} {f.unit}".strip()):
            return name
    return ""


def left_over(m: Meaning, e: Evidence, free: list[Link]) -> list[str]:
    """Values the question names and no condition uses, as problems for one more reading."""
    out = []
    columns = DATASETS[m.dataset or "positions"].fields
    labels = [
        columns[c.field].en
        for c in m.filters
        if c.field in columns and columns[c.field].type == "flag"
    ]
    for x in free:
        if set(range(x.start, x.end)) <= e.used:
            continue
        if not x.sure:  # "flagged for sanctions": only used when the model agrees
            column = next((f for d, f, _ in sorted(x.homes) if d == m.dataset), None)
            if (
                column
                and column not in {c.field for c in m.filters}
                and e.confirm(
                    columns[column].question
                    if columns[column].type == "flag"
                    else f"{columns[column].en} = {x.label.replace('_', ' ')}"
                )
            ):
                _add(m, x, e)
            continue
        if x.group == "kind" and m.metric in ("gap", "gap_cause", "around_events"):
            continue
        label = next((t for t in labels if norm(x.label) in norm(t)), None)
        if label:
            labels.remove(label)
            continue
        if _bound(m, x, e) or _add(m, x, e):
            continue
        if ordinary(x.words) and e.confirm(f"{x.label} (a name) is meant by {x.words}") is False:
            continue  # "المسافة الكلية" sounds like Kiel
        where = sorted({f"{f} in {d}" for d, f, _ in x.homes})
        out.append(
            f'"{x.words.lower()}" in the question is not used '
            f"({x.label}: {', '.join(where) or 'no table holds it'})"
        )
    return out


def _bound(m: Meaning, x: Link, e: Evidence) -> bool:
    """ "ships going to Egypt" is no ship of Egypt: a yes/no column can hold the place."""
    used = {c.field for c in m.filters}
    for name, f in DATASETS[m.dataset or "positions"].fields.items():
        names_it = f.type == "flag" and name not in used and norm(x.label) in norm(f.en)
        if names_it and e.confirm(f.question) is True:
            m.filters.append(Condition(field=name, op="=", value="1", said=x.words.lower()))
            return True
    return False


def _add(m: Meaning, x: Link, e: Evidence) -> bool:
    """Take a named value as a condition when only one column of the table can hold it."""
    here = {f: s for d, f, s in x.homes if d == m.dataset}
    if "destination" in here:
        here.pop("dest_port", None)  # the same thing, written differently
    columns = DATASETS[m.dataset or "positions"].fields
    yes = sorted(here)
    if len(yes) > 1:
        yes = [f for f in yes if e.confirm(f"{columns[f].en} = {x.label}")]
    if len(yes) != 1:
        return False
    op = "!=" if e.without(x.words.lower()) else "="
    m.filters.append(Condition(field=yes[0], op=op, value=here[yes[0]], said=x.words.lower()))
    return True


__all__ = ["Evidence", "gather", "ground", "grouped", "left_over", "said_number"]
