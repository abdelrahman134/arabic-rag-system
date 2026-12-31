"""Run a Meaning: parameterised, read-only SQL over the typed views. All numbers come from here.

Every constraint of the meaning is either in the query or reported in ``Outcome.problem``;
nothing is dropped silently.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import duckdb
from rapidfuzz import fuzz, process

from app.understanding.entities import Identity, norm
from app.understanding.layer import COUNTRIES, DATASETS, Dataset
from app.understanding.meaning import SHIP_LISTS, Condition, Meaning
from app.understanding.relations import RELATION_FIELDS, RELATIONS, run_relation
from app.understanding.slots import MONTH
from app.understanding.store import Store, q
from app.understanding.values import ValueIndex, words_of

logger = logging.getLogger(__name__)
EARTH_KM = 6371.0088
#: A silence longer than this is listed as a gap when the question gives no threshold.
DEFAULT_GAP_HOURS = 6.0
LIST_LIMIT = 50
SHIPS_KEPT = 5000  # ships of a list that are kept for the export; the text names the first ones
FEW_GROUPS = 10  # so many categories are shown even when only the first was asked for
ROW_LIMIT = 100_000  # rows read to describe a selection (never all shown)
POSITION_METRICS = {"speed", "distance", "gap", "position", "active_days", "movement"}


@dataclass
class Outcome:
    """What the data says, before wording."""

    # ok | last_seen | empty | ambiguous | unknown_vessel | not_recorded | cannot | unavailable
    status: str
    meaning: Meaning
    rows: list[dict[str, Any]] = field(default_factory=list)
    #: identities used, or the options to choose from
    vessels: list[Identity] = field(default_factory=list)
    #: (kind, detail) of a constraint or value that could not be applied
    problem: tuple[str, str] | None = None
    options: list[str] = field(default_factory=list)
    coverage: dict[str, Any] | None = None
    sql: str = ""
    params: list[Any] = field(default_factory=list)
    truncated: int = 0  # rows not shown
    #: limits a relation used (radius, minutes); always stated in the answer
    limits: dict[str, float] = field(default_factory=dict)


class Cannot(Exception):
    """A constraint cannot be applied; carries what to tell the user."""

    def __init__(self, kind: str, detail: str, options: list[str] | None = None) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind, self.detail, self.options = kind, detail, options or []


# ---------------------------------------------------------------------- values
def resolve_value(store: Store, d: Dataset, name: str, raw: str) -> str:
    """The stored value a filter means (code, label in either language, or a close spelling)."""
    f = d.fields[name]
    text = raw.strip()
    if f.type == "flag":
        yes = {"1", "yes", "true", "نعم", "y"}
        return "1" if text.lower() in yes else "0"
    stored = store.values.get(d.name, {}).get(name, [])
    if store.index.value_index is None:
        store.index.value_index = ValueIndex(store.values)
    hits = store.index.value_index.link(text)
    if len(hits) == 1 and hits[0].start == 0 and len(words_of(text)) == hits[0].end:
        homes = {str(s) for ds, f, s in hits[0].homes if (ds, f) == (d.name, name)}
        if len(homes) == 1:
            return homes.pop()
        if name == hits[0].group == "flag" and not homes:
            return str(hits[0].label)  # a country that no row has: counted as none, never replaced
    if name == "flag":
        for code, names in COUNTRIES.items():
            if text.lower() in {code.lower(), *(n.lower() for n in names)}:
                for s in stored:
                    if s == code or s.lower() == names[0].lower():
                        return s
                raise Cannot("value", raw, stored[:12])
    wanted = {norm(text)}
    for code, labels in f.values.items():
        if norm(text) in {norm(code), *(norm(x) for x in labels)}:
            wanted.add(norm(code))
    for s in stored:
        if norm(s) in wanted:
            return s
    if stored:
        best = process.extractOne(norm(text), {s: norm(s) for s in stored}, scorer=fuzz.ratio)
        if best and best[1] >= 85:
            return str(best[2])
        contains = [s for s in stored if norm(text) and f" {norm(text)} " in f" {norm(s)} "]
        if len(contains) == 1:
            return contains[0]
        raise Cannot("value", raw, stored[:12])
    return text


def _number(raw: str) -> float:
    try:
        return float(raw.replace(",", "").split()[0])
    except (ValueError, IndexError) as exc:
        raise Cannot("value", raw) from exc


# ---------------------------------------------------------------------- vessels
def resolve_vessels(
    m: Meaning, store: Store, known: dict[str, list[Identity]]
) -> list[Identity] | Outcome:
    """One identity per vessel of the meaning, or the question to ask."""
    out: list[Identity] = []
    for v in m.vessels:
        hits = known.get(v) or store.index.by_id.get(v) or store.index.name_matches(v)
        if not hits:
            return Outcome("unknown_vessel", m, problem=("vessel", v))
        ds = m.dataset or "positions"
        family = {ds} | (
            {"tracked", "positions", "events"}
            if ds in ("positions", "events", "tracked")
            else set()
        )
        near = [h for h in hits if h.datasets & family]
        named = [h for h in near if h.name]
        hits = _merge(named or near or hits)
        if len(hits) > 1:
            return Outcome("ambiguous", m, vessels=hits, problem=("vessel", v))
        out.append(hits[0])
    return out


def _merge(hits: list[Identity]) -> list[Identity]:
    by: dict[str, Identity] = {}
    for h in hits:
        by.setdefault(h.mmsi or f"name:{norm(h.name or '')}", h)
    return list(by.values())


# ---------------------------------------------------------------------- query building
class _Query:
    def __init__(self, store: Store, m: Meaning, d: Dataset, vessels: list[Identity]) -> None:
        self.store, self.m, self.d, self.vessels = store, m, d, vessels
        self.where: list[str] = []
        self.params: list[Any] = []
        self.gap: list[Condition] = []
        self.near: dict[str, float] = {}
        self.start: datetime | None = None  # the period begins here
        self.detail = False  # do not use the daily summaries
        self._vessels()
        self._own = len(self.where), len(self.params)  # conditions on the vessels come first
        self._time()
        self._any: dict[str, tuple[int, int]] = {}
        for c in m.filters:
            self._filter(c)

    def _vessels(self) -> None:
        if not self.vessels:
            return
        if self.d.vessel_id:
            ids = [v.mmsi for v in self.vessels if v.mmsi]
            if len(ids) != len(self.vessels):
                raise Cannot("identity", ", ".join(v.label for v in self.vessels if not v.mmsi))
            self.where.append(f"mmsi IN ({', '.join('?' * len(ids))})")
            self.params += ids
        else:
            names = [(v.name or "").upper() for v in self.vessels]
            col = q(self.d.vessel_name or "name")
            self.where.append(f"upper({col}) IN ({', '.join('?' * len(names))})")
            self.params += names

    def _time(self) -> None:
        col = self.d.time
        if not (self.m.date_from or self.m.date_to or self.m.last_days or self.m.hours):
            return
        if not col:
            raise Cannot("time", self.d.name)
        if self.m.last_days or self.m.hours:
            end = self.store.until
            if end is not None:
                self.start = end - timedelta(days=self.m.last_days or 0, hours=self.m.hours or 0)
                self.where.append(f"{q(col)} >= ?")
                self.params.append(self.start)
        if self.m.date_from:
            self.start = datetime.fromisoformat(self.m.date_from)
            self.where.append(f"{q(col)} >= ?")
            self.params.append(self.start)
        if self.m.date_to:
            self.where.append(f"{q(col)} < ?")
            self.params.append(datetime.fromisoformat(self.m.date_to) + timedelta(days=1))

    def _filter(self, c: Condition) -> None:
        if c.field == "gap_hours":
            if self.m.metric != "gap":
                raise Cannot("filter", f"gap {c.op} {c.value}")
            self.gap.append(c)
            return
        if c.field in RELATION_FIELDS:
            if self.m.metric not in RELATIONS:
                raise Cannot("filter", f"{c.field} {c.op} {c.value}")
            self.near[c.field] = _number(c.value)
            return
        if c.field == "id":
            self.where.append("lower(id) = lower(?)")
            self.params.append(c.value)
            return
        f = self.d.fields.get(c.field)
        if c.op == "!=" and c.field in ("mmsi", "imo", "name", "ship", self.d.vessel_name):
            self._except(c)
            return
        if f is None:
            raise Cannot("filter", f"{c.field} {c.op} {c.value}")
        if f.type in ("number", "integer"):
            self.where.append(f"{q(c.field)} {c.op} ?")
            self.params.append(_number(c.value))
        elif f.type == "time":
            self.where.append(f"{q(c.field)} {c.op} ?")
            try:
                self.params.append(datetime.fromisoformat(c.value[:10]))
            except ValueError as exc:
                raise Cannot("value", c.value) from exc
        else:
            if c.op not in ("=", "!="):
                raise Cannot("filter", f"{c.field} {c.op} {c.value}")
            value = resolve_value(self.store, self.d, c.field, c.value)
            c.value = value
            if c.op == "=" and c.field in self._any:  # another value of the same column
                w, p = self._any[c.field]
                self.where[w] = self.where[w].replace(" = ?", " IN (?)").replace("?)", "?, ?)")
                self.params.insert(p, value)
                self._any = {k: (a, b + (b > p)) for k, (a, b) in self._any.items()}
                return
            if c.op == "=":
                self._any[c.field] = (len(self.where), len(self.params) + 1)
            self.where.append(f"{q(c.field)} {c.op} ?")
            self.params.append(value)

    def _except(self, c: Condition) -> None:
        """All but one vessel, named in any way."""
        hits = self.store.index.by_id.get(c.value) or self.store.index.name_matches(c.value)
        if not hits:
            raise Cannot("value", c.value)
        if self.d.vessel_id:
            keys, column = sorted({h.mmsi for h in hits if h.mmsi}), "mmsi"
        else:
            keys = sorted({(h.name or "").upper() for h in hits})
            column = f"upper({q(self.d.vessel_name or 'name')})"
        self.where.append(f"{column} NOT IN ({', '.join('?' * len(keys))})")
        self.params += keys

    @property
    def clause(self) -> str:
        return f" WHERE {' AND '.join(self.where)}" if self.where else ""

    def base(self) -> str:
        return f"(SELECT * FROM {q(self.d.name)}{self.clause})"

    def everyone(self) -> tuple[str, list[Any]]:
        """The same rows without the vessel condition, and their parameters."""
        n, k = self._own
        rest = self.where[n:]
        clause = f" WHERE {' AND '.join(rest)}" if rest else ""
        return f"(SELECT * FROM {q(self.d.name)}{clause})", self.params[k:]

    def steps(self) -> str:
        """Positions with the time and distance since the vessel's previous position."""
        return (
            f"(SELECT *, {self.silent()} AS gap_hours, "
            "CASE WHEN prev_lat IS NOT NULL THEN "  # least() skips NULL: guard the first position
            f"2 * {EARTH_KM} * asin(sqrt(least(1.0, pow(sin(radians(lat - prev_lat) / 2), 2) + "
            "cos(radians(prev_lat)) * cos(radians(lat)) * "
            "pow(sin(radians(lon - prev_lon) / 2), 2)))) END AS km FROM ("
            'SELECT *, lag("time") OVER w AS prev_time, lag(lat) OVER w AS prev_lat, '
            f"lag(lon) OVER w AS prev_lon FROM {self.base()} "
            'WINDOW w AS (PARTITION BY mmsi ORDER BY "time")))'
        )

    def silent(self) -> str:
        """Hours without a report of the ship while other ships were reported.

        A time in which no ship at all has a report is a missing delivery, not a silent ship.
        """
        hours = "date_diff('second', prev_time, \"time\") / 3600.0"
        for a, b in self.store.silences:
            lo, hi = f"greatest(prev_time, TIMESTAMP '{a}')", f"least(\"time\", TIMESTAMP '{b}')"
            hours += f" - greatest(0, date_diff('second', {lo}, {hi})) / 3600.0"
        return (
            f"({hours})"
            if not self.store.silences
            else (f"CASE WHEN prev_time IS NOT NULL THEN {hours} END")
        )

    def daily_steps(self) -> str | None:
        """The distances from the daily summaries, when they say exactly the same as the reports:
        whole days, no condition on single reports."""
        m = self.m
        if self.detail or not self.store.has_days or self.d.name != "positions":
            return None
        if (
            m.filters
            or m.last_days
            or m.hours
            or m.group_by not in (None, "vessel", "day", "month")
        ):
            return None
        return (
            '(SELECT mmsi, "time", CASE WHEN _r = 1 THEN km WHEN km IS NULL THEN km_in '
            "ELSE km + coalesce(km_in, 0) END AS km FROM (SELECT *, row_number() OVER "
            '(PARTITION BY mmsi ORDER BY "time") AS _r FROM (SELECT mmsi, first AS "time", km, '
            f"km_in FROM days){self.clause}))"
        )

    def long_gaps(self) -> str | None:
        """The gaps that are longer than usual, found at the import."""
        m = self.m
        if self.detail or not self.store.has_days or self.d.name != "positions":
            return None
        own = [c for c in m.filters if c.field != "gap_hours"]
        if own or m.group_by not in (None, "vessel", "day", "month"):
            return None
        if self.gap and not any(
            c.op in (">", ">=") and _number(c.value) >= DEFAULT_GAP_HOURS for c in self.gap
        ):
            return None
        since = f"WHERE prev_time >= TIMESTAMP '{self.start}'" if self.start else ""
        return (
            f"(SELECT * REPLACE ({self.silent()} AS gap_hours) FROM "
            f"(SELECT * FROM gaps {since}){self.clause})"
        )


_AGG = {
    "min": "min({c})",
    "max": "max({c})",
    "avg": "avg({c})",
    "median": "median({c})",
    "sum": "sum({c})",
    "count": "count({c})",
}


def _group_columns(d: Dataset, group: str) -> tuple[str, str]:
    """(select expression, alias) of a grouping."""
    if group == "vessel":
        return ("mmsi" if d.vessel_id else q(d.vessel_name or "name")), "vessel"
    if group in ("day", "month"):
        if not d.time:
            raise Cannot("group", group)
        fmt = "%Y-%m-%d" if group == "day" else "%Y-%m"
        return f"strftime({q(d.time)}, '{fmt}')", group
    if group not in d.fields:
        raise Cannot("group", group)
    return q(group), group


def _value_sql(x: _Query, metric: str, agg: str | None) -> tuple[str, str]:
    """(relation, aggregate expression) of a metric that has one number per group."""
    if metric == "records":
        return x.base(), "count(*)"
    if metric == "vessels":
        col = "mmsi" if x.d.vessel_id else q(x.d.vessel_name or "name")
        return x.base(), f"count(DISTINCT {col})"
    if metric == "active_days":
        if not x.d.time:
            raise Cannot("metric", metric)
        return x.base(), f"count(DISTINCT CAST({q(x.d.time)} AS DATE))"
    if metric == "distance":
        return x.daily_steps() or x.steps(), "sum(km)"
    if metric == "gap":
        cond = " AND ".join(f"gap_hours {c.op} {_number(c.value)!r}" for c in x.gap)
        rel = (x.long_gaps() if agg in ("count", "max") else None) or x.steps()
        if agg == "count":
            return rel, f"count(*) FILTER (WHERE {cond or f'gap_hours > {DEFAULT_GAP_HOURS}'})"
        rel = f"(SELECT * FROM {rel} WHERE gap_hours IS NOT NULL{' AND ' + cond if cond else ''})"
        return rel, _AGG.get(agg or "max", "max({c})").format(c="gap_hours")
    f = x.d.fields.get(metric)
    if f is None or metric == "time":
        raise Cannot("metric", metric)
    if agg == "different":
        return x.base(), f"count(DISTINCT {q(metric)})"
    if f.type not in ("number", "integer") and agg != "count":
        raise Cannot("metric", metric)
    how = agg if agg in _AGG else "avg"
    if how == "count" and f.type == "flag":
        return x.base(), f"count(*) FILTER (WHERE {q(metric)} = '1')"
    return x.base(), _AGG[how].format(c=q(metric))


# ---------------------------------------------------------------------- entry
def normalise(m: Meaning, vessels: list[Identity], store: Store) -> Meaning:
    """Route a metric to the table that holds it (motion history lives in positions)."""
    m = m.model_copy(deep=True)
    if m.dataset not in ("positions", None) and m.metric in POSITION_METRICS:
        d = DATASETS[m.dataset or "positions"]
        computed = m.metric not in d.fields or (
            m.dataset == "tracked" and m.agg not in (None, "value")
        )
        if m.metric == "position" and vessels and "lat" in d.fields and m.dataset != "tracked":
            m.metric, m.agg, m.group_by = "details", None, None  # its row holds the place
        elif computed and not (m.metric == "active_days" and d.time == "time"):
            m.dataset = "positions"
    if m.metric in RELATIONS:
        if m.metric in ("gap_cause", "around_events", "shared_names") or (
            m.metric == "nearby" and not m.record_id
        ):
            m.dataset = "positions"
        return m
    if m.dataset == "positions" and m.metric not in (
        "records",
        "vessels",
        "time",
        "details",
        *POSITION_METRICS,
        *DATASETS["positions"].fields,
    ):
        m.dataset = "tracked"
    if (
        m.dataset == "positions"
        and any(
            c.field not in DATASETS["positions"].fields
            and c.field not in ("gap_hours", "id")
            and c.field in DATASETS["tracked"].fields
            for c in m.filters
        )
        and m.metric in ("records", "vessels")
    ):
        m.dataset = "tracked"
    # A property of a ship that is not in the tracked register: use the table that has it.
    if m.dataset == "tracked" and vessels and not any("tracked" in v.datasets for v in vessels):
        for other in ("contacts", "military"):
            if other in store.datasets and all(other in v.datasets for v in vessels):
                m.dataset = other
                break
    if m.metric == "details" and m.dataset == "positions" and vessels:
        m.dataset = next(
            (
                n
                for n in ("tracked", "contacts", "military", "sightings")
                if all(n in v.datasets for v in vessels)
            ),
            "tracked",
        )
    d = DATASETS[m.dataset or "positions"]
    if (
        m.metric in d.fields
        and d.fields[m.metric].type in ("text", "flag")
        and not (vessels or m.group_by)
        and m.agg in ("count", "list", "value", None)
    ):
        m.group_by, m.metric, m.agg = m.metric, "records", "count"
    if (
        m.metric in d.fields
        and m.agg in ("min", "max")
        and not vessels
        and not m.group_by
        and (d.vessel_name and d.fields[m.metric].type in ("integer", "number", "time"))
    ):
        m.group_by, m.order, m.limit = "vessel", "asc" if m.agg == "min" else "desc", 1
    if m.metric == "vessels" and m.group_by == "vessel":
        m.metric, m.agg = "records", "count"
    if m.having and m.metric in ("records", "vessels"):
        m.agg = "count"  # "list the ships seen at least 10 times" counts them first
    return m


def names_only(m: Meaning) -> bool:
    """A list of ships from a table with one row for each: their count is always 1."""
    plain = m.metric == "records" and m.agg == "count" and not (m.having or m.order)
    return plain and m.group_by == "vessel" and m.dataset in SHIP_LISTS


def run(m: Meaning, store: Store, known: dict[str, list[Identity]] | None = None) -> Outcome:
    """Execute ``m`` (``known``: identities already linked to its vessel strings)."""
    if m.dataset and m.dataset not in store.datasets:
        return Outcome("unavailable", m, problem=("dataset", m.dataset))
    vessels = resolve_vessels(m, store, known or {})
    if isinstance(vessels, Outcome):
        return vessels
    m = normalise(m, vessels, store)
    if m.dataset not in store.datasets:
        return Outcome("unavailable", m, problem=("dataset", m.dataset or ""))
    d = DATASETS[m.dataset or "positions"]
    if m.group_by not in (None, "vessel", *d.fields) and not (
        m.group_by in ("day", "month") and d.time
    ):
        if m.metric not in ("details", "position", "movement"):
            return Outcome("cannot", m, vessels=vessels, problem=("filter", m.group_by or ""))
        m.group_by = None  # one row per vessel anyway
    try:
        x = _Query(store, m, d, vessels)
        out = _run(x)
    except Cannot as c:
        return Outcome("cannot", m, vessels=vessels, problem=(c.kind, c.detail), options=c.options)
    except duckdb.Error as exc:  # a combination no table can answer: say so, never fail
        logger.warning("query failed: %s of %s: %s", m.metric, m.dataset, str(exc)[:200])
        return Outcome("cannot", m, vessels=vessels, problem=("metric", m.metric or ""))
    out.vessels = out.vessels or vessels
    if d.time and out.status in ("ok", "empty"):
        col = q(d.time)
        out.coverage = store.rows(
            f"SELECT min({col}) AS first, max({col}) AS last, count(*) AS n FROM {x.base()}",
            x.params,
        )[0]
        if out.status == "empty" or not out.coverage["n"]:
            out.coverage = store.rows(
                f"SELECT min({col}) AS first, max({col}) AS last, count(*) AS n FROM {q(d.name)}"
            )[0]
            if vessels and (m.date_from or m.date_to):  # the time that these ships have data for
                own = m.model_copy(update={"date_from": None, "date_to": None, "filters": []})
                y = _Query(store, own, d, vessels)
                sql = f"SELECT min({col}) AS first, max({col}) AS last FROM {y.base()}"
                out.coverage["own"] = store.rows(sql, y.params)[0]
    return out


def _run(x: _Query) -> Outcome:
    m, d, store = x.m, x.d, x.store

    def done(sql: str, **extra: Any) -> Outcome:
        rows = store.rows(sql, x.params)
        return Outcome("ok" if rows else "empty", m, rows=rows, sql=sql, params=x.params, **extra)

    if m.metric in RELATIONS:
        return run_relation(x)
    if m.record_id:
        if "id" not in {r[0] for r in store.con.execute(f"DESCRIBE {q(d.name)}").fetchall()}:
            raise Cannot("filter", m.record_id)
        out = Outcome(
            "ok",
            m,
            sql=f"SELECT * FROM {q(d.name)} WHERE lower(id) = lower(?)",
            params=[m.record_id],
        )
        out.rows = store.rows(out.sql, out.params)
        if not out.rows:
            out.status, out.problem = "empty", ("record", m.record_id)
        return out

    n = store.rows(f"SELECT count(*) n FROM {x.base()}", x.params)[0]["n"]
    counting = (
        m.metric in ("records", "vessels", "active_days") and not m.group_by and m.agg != "list"
    )
    if (n == 0 and not (counting and not (x.vessels and _absent(x)))) or (n == 0 and _outside(x)):
        return _last_seen(x) or Outcome(
            "empty", m, vessels=x.vessels, sql=x.base(), params=x.params
        )

    if m.metric == "details":
        latest = f" ORDER BY {q(d.time)} DESC NULLS LAST" if d.time else ""  # "the most recent"
        return done(f"SELECT * FROM {x.base()}{latest} LIMIT {ROW_LIMIT}")
    if m.metric == "movement":
        return done(
            'SELECT mmsi, count(*) AS records, min("time") AS first, max("time") AS last, '
            'sum(km) AS distance, count(DISTINCT CAST("time" AS DATE)) AS active_days, '
            'arg_max(lat, "time") AS lat, arg_max(lon, "time") AS lon, avg(speed) AS speed '
            f"FROM {x.steps()} GROUP BY mmsi"
        )
    if m.metric == "position":
        f = "arg_min" if m.agg == "min" else "arg_max"
        t = "min" if m.agg == "min" else "max"
        return done(
            f'SELECT mmsi, {t}("time") AS "time", {f}(lat, "time") AS lat, {f}(lon, "time") AS lon '
            f"FROM {x.base()} GROUP BY mmsi"
        )
    time_field = m.metric in d.fields and d.fields[m.metric].type == "time"
    if m.metric == "time" or (time_field and not (x.vessels and m.agg in (None, "value"))):
        return _time(x, done)
    if m.metric == "gap" and m.agg == "list" and m.group_by != "vessel":
        cond = " AND ".join(f"gap_hours {c.op} {_number(c.value)!r}" for c in x.gap)
        out = done(
            'SELECT mmsi, prev_time AS "from", "time" AS "to", gap_hours FROM '
            f"{x.long_gaps() or x.steps()} "
            f"WHERE {cond or f'gap_hours > {DEFAULT_GAP_HOURS}'} ORDER BY prev_time"
        )
        return _cut(out, m.limit)
    if (
        m.metric in d.fields
        and x.vessels
        and m.agg in (None, "value", "list")
        and (d.vessel_name or d.name == "screening")
    ):
        out = done(f"SELECT DISTINCT {_label(d)} AS vessel, {q(m.metric)} AS value FROM {x.base()}")
        if all(r["value"] is None for r in out.rows):
            out.status = "not_recorded"
        return out
    if m.metric == "speed" and d.name == "positions" and m.agg in (None, "value", "list"):
        return done(
            'SELECT mmsi, arg_max(speed, "time") FILTER (WHERE speed IS NOT NULL) AS latest, '
            f"avg(speed) AS avg, max(speed) AS max, count(speed) AS n FROM {x.base()} GROUP BY mmsi"
        )
    if m.metric in ("records", "vessels") and m.agg == "list" and not m.group_by:
        if m.metric == "vessels" or d.name == "positions":
            m.group_by, m.agg, m.metric = "vessel", "count", "records"
        else:
            order = f" ORDER BY {q(d.time)} DESC" if d.time else ""
            out = done(f"SELECT * FROM {x.base()}{order}")
            total = len(out.rows)
            out = _cut(out, m.limit or 10)
            out.truncated = 0 if m.limit else total - len(out.rows)
            return out

    if m.compare and not m.group_by:
        m.group_by = "vessel"
    agg = m.agg
    if m.metric == "gap" and agg in (None, "list"):
        agg = "count"
    if m.metric == "gap" and agg == "max" and not x.gap:
        _longest(x, done)
    rel, expr = _value_sql(x, m.metric or "records", agg)
    if m.group_by:
        g, alias = _group_columns(d, m.group_by)
        order = {"asc": "value ASC", "desc": "value DESC"}.get(m.order or "", "")
        if m.group_by in ("day", "month") and not (m.limit and m.order):
            order = "1"
        extra = ""
        if m.group_by == "vessel" and m.metric == "gap" and agg == "count":
            extra = ", max(gap_hours) AS longest"
        having = (
            " HAVING value > 0"
            if m.metric == "gap" and agg == "count"
            else " HAVING value IS NOT NULL"
        )
        if m.having:
            having += f" AND value {m.having.op} {float(m.having.value)!r}"
        out = done(
            f"SELECT {g} AS {q(alias)}, {expr} AS value{extra} FROM {rel} GROUP BY 1{having} "
            f"ORDER BY {order or 'value DESC'}, 1"
        )
        # "which severity is most frequent" and "split by severity" are easily confused by a
        # small model: a few categories are all shown, the first one is named
        if m.group_by == "vessel" and names_only(m):
            named = {
                k: next((i.name for i in v if i.name), k) for k, v in store.index.by_id.items()
            }
            out.rows.sort(key=lambda r: str(named.get(str(r["vessel"]), r["vessel"])))
        few = m.group_by not in ("vessel", "day", "month") and len(out.rows) <= FEW_GROUPS
        return _cut(out, None if few and m.limit == 1 else m.limit)
    out = done(f"SELECT {expr} AS value FROM {rel}")
    if out.rows and out.rows[0]["value"] is None:
        out.status = "not_recorded"
    return out


def _longest(x: _Query, done: Any) -> None:
    """The stored gaps are those over six hours: a shorter longest gap needs all reports."""
    rel = x.long_gaps()
    if rel is None:
        return
    if x.m.group_by is None:
        found = done(f"SELECT max(gap_hours) AS value FROM {rel}").rows
    else:
        n = x.m.limit if x.m.order == "desc" and not x.m.having else None
        if x.m.group_by != "vessel" or not n:
            x.detail = True
            return
        sql = f"SELECT mmsi, max(gap_hours) AS value FROM {rel} GROUP BY 1 "
        found = done(f"{sql} ORDER BY value DESC LIMIT {n}").rows
        x.detail = len(found) < n
    x.detail |= any((r["value"] or 0) <= DEFAULT_GAP_HOURS for r in found)


def _last_seen(x: _Query) -> Outcome | None:
    """A ship without any AIS report: its last speed in the area contacts, if they have one."""
    m, d = x.m, DATASETS["contacts"]
    whole = not (m.date_from or m.date_to or m.last_days or m.hours or m.filters or m.group_by)
    if m.dataset != "positions" or m.metric != "speed" or not whole or len(x.vessels) != 1:
        return None
    if not (_absent(x) and d.name in x.store.datasets and x.vessels[0].mmsi):
        return None
    sql = (
        f'SELECT speed AS value, last_seen AS "at" FROM {q(d.name)} '
        "WHERE mmsi = ? AND speed IS NOT NULL ORDER BY last_seen DESC LIMIT 1"
    )
    rows = x.store.rows(sql, [x.vessels[0].mmsi])
    if not rows:
        return None
    seen = m.model_copy(update={"dataset": d.name, "agg": None})
    return Outcome("last_seen", seen, rows, x.vessels, sql=sql, params=[x.vessels[0].mmsi])


def _absent(x: _Query) -> bool:
    """The vessel has no row at all in this table (different from a filter matching nothing)."""
    ids = [v.mmsi for v in x.vessels if v.mmsi]
    if not ids or not x.d.vessel_id:
        return False
    sql = f"SELECT count(*) n FROM {q(x.d.name)} WHERE mmsi IN ({', '.join('?' * len(ids))})"
    return bool(x.store.rows(sql, ids)[0]["n"] == 0)


def _outside(x: _Query) -> bool:
    """The asked period lies outside the time that the table covers: no data, which is not zero."""
    m, col = x.m, x.d.time
    if not col or not (m.date_from or m.date_to):
        return False
    c = x.store.rows(f"SELECT min({q(col)}) a, max({q(col)}) b FROM {q(x.d.name)}")[0]
    if c["a"] is None:
        return True
    first, last = c["a"].strftime("%Y-%m-%d"), c["b"].strftime("%Y-%m-%d")
    return bool((m.date_to and m.date_to < first) or (m.date_from and m.date_from > last))


def _cut(out: Outcome, limit: int | None) -> Outcome:
    ships = out.meaning.group_by == "vessel"
    keep = min(limit or LIST_LIMIT, LIST_LIMIT) if not ships else (limit or SHIPS_KEPT)
    if len(out.rows) > keep:
        # an explicit "top N" is not a truncation
        out.truncated = 0 if limit else len(out.rows) - keep
        out.rows = out.rows[:keep]
    return out


def _label(d: Dataset) -> str:
    return "mmsi" if d.vessel_id else q(d.vessel_name or "name")


def _time(x: _Query, done: Any) -> Outcome:
    m, d = x.m, x.d
    col = q(m.metric) if m.metric in d.fields and m.metric != "time" else q(d.time or "time")
    if m.agg in ("min", "max"):
        f = m.agg
        who = f", arg_{f}({_label(d)}, {col}) AS vessel"
        if m.group_by == "vessel" or len(x.vessels) > 1:
            order = "ASC" if (m.order or ("asc" if f == "min" else "desc")) == "asc" else "DESC"
            out = done(
                f"SELECT {_label(d)} AS vessel, {f}({col}) AS value FROM {x.base()} "
                f"GROUP BY 1 ORDER BY value {order}"
            )
            return _cut(out, m.limit)
        return done(f"SELECT {f}({col}) AS value{who} FROM {x.base()}")  # type: ignore[no-any-return]
    return done(f"SELECT min({col}) AS first, max({col}) AS last, count(*) AS n FROM {x.base()}")  # type: ignore[no-any-return]


def month_year(store: Store, dataset: str, month: int) -> list[int]:
    """Years in which the data has that month (a month named without a year)."""
    d = DATASETS[dataset]
    if not d.time or dataset not in store.datasets:
        return []
    c = q(d.time)
    return [
        int(r["y"])
        for r in store.rows(
            f"SELECT DISTINCT year({c}) y FROM {q(dataset)} WHERE month({c}) = ? ORDER BY 1",
            [month],
        )
    ]


__all__ = ["MONTH", "Outcome", "date", "month_year", "resolve_value", "run"]
