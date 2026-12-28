"""Known answers for the synthetic SSB fixture.

Plain Python over the generated rows: no application code, no DuckDB, own haversine. Each
``truth:`` entry in the question files names one function here. A truth is what a correct
answer must contain:

* ``numbers``  every value must appear (within :data:`TOLERANCE`);
* ``names``    every name must appear;
* ``dates``    every (y, m, d) must appear;
* ``state``    ``answer`` | ``clarify`` | ``not_found``.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from itertools import pairwise
from typing import Any

from eval.ssb.synthetic.generate import build

#: One scoring tolerance for every computed quantity: half a unit of the second decimal
#: (answers are displayed with 2 decimals; see docs/DECISIONS.md D-33-2).
TOLERANCE = 0.0051


@lru_cache(maxsize=1)
def tables() -> dict[str, list[dict[str, Any]]]:
    return build()


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _vessel(name: str) -> dict[str, Any]:
    hits = [v for v in tables()["vessels"] if v["name"] == name]
    assert len(hits) == 1, name
    return hits[0]


def _fixes(name: str) -> list[dict[str, Any]]:
    return [f for f in tables()["fixes"] if f["mmsi"] == _vessel(name)["mmsi"]]


def _km(a: dict[str, Any], b: dict[str, Any]) -> float:
    la, lb = math.radians(a["lat"]), math.radians(b["lat"])
    d = (
        math.sin((lb - la) / 2) ** 2
        + math.cos(la) * math.cos(lb) * math.sin(math.radians(b["lon"] - a["lon"]) / 2) ** 2
    )
    return 2 * 6371.0088 * math.asin(math.sqrt(d))


def _track(fx: list[dict[str, Any]]) -> float:
    return sum(_km(a, b) for a, b in pairwise(fx))


def _gaps(fx: list[dict[str, Any]]) -> list[tuple[float, datetime]]:
    return [
        ((_t(b["at"]) - _t(a["at"])).total_seconds() / 3600, _t(a["at"])) for a, b in pairwise(fx)
    ]


def _by_vessel() -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for f in tables()["fixes"]:
        out[f["mmsi"]].append(f)
    return out


def _name(mmsi: int) -> str:
    return str(next(v["name"] for v in tables()["vessels"] if v["mmsi"] == mmsi))


def _day(dt: datetime) -> tuple[int, int, int]:
    return dt.year, dt.month, dt.day


def ans(
    numbers: Any = (), names: Any = (), dates: Any = (), state: str = "answer", **extra: Any
) -> dict[str, Any]:
    return {
        "numbers": [round(float(n), 4) for n in numbers],
        "names": list(names),
        "dates": list(dates),
        "state": state,
        **extra,
    }


def fix_count(name: str, month: str = "") -> dict[str, Any]:
    return ans([sum(f["at"].startswith(month) for f in _fixes(name))], [name])


def first_time(name: str) -> dict[str, Any]:
    return ans([], [name], [_day(_t(_fixes(name)[0]["at"]))], clock=_fixes(name)[0]["at"][11:16])


def last_time(name: str) -> dict[str, Any]:
    return ans([], [name], [_day(_t(_fixes(name)[-1]["at"]))], clock=_fixes(name)[-1]["at"][11:16])


def _sog(name: str) -> list[float]:
    return [f["sog"] for f in _fixes(name) if f["sog"] is not None]


def avg_speed(name: str) -> dict[str, Any]:
    return ans([sum(_sog(name)) / len(_sog(name))], [name])


def max_speed(name: str) -> dict[str, Any]:
    return ans([max(_sog(name))], [name])


def distance(name: str) -> dict[str, Any]:
    return ans([_track(_fixes(name))], [name])


def longest_gap(name: str) -> dict[str, Any]:
    return ans([max(_gaps(_fixes(name)))[0]], [name])


def gap_count(name: str, hours: float) -> dict[str, Any]:
    return ans([sum(g > hours for g, _ in _gaps(_fixes(name)))], [name])


def gap_list(name: str, hours: float) -> dict[str, Any]:
    big = [g for g, _ in _gaps(_fixes(name)) if g > hours]
    return ans(big, [name])


def active_days(name: str) -> dict[str, Any]:
    return ans([len({f["at"][:10] for f in _fixes(name)})], [name])


def last_position(name: str) -> dict[str, Any]:
    f = _fixes(name)[-1]
    return ans([f["lat"], f["lon"]], [name], tolerance=0.0011)


def _compare(fn: Any, a: str, b: str) -> dict[str, Any]:
    return ans(fn(a)["numbers"] + fn(b)["numbers"], [a, b])


def compare_fixes(a: str, b: str) -> dict[str, Any]:
    return _compare(fix_count, a, b)


def compare_distance(a: str, b: str) -> dict[str, Any]:
    return _compare(distance, a, b)


def compare_avg_speed(a: str, b: str) -> dict[str, Any]:
    return _compare(avg_speed, a, b)


def compare_gap(a: str, b: str) -> dict[str, Any]:
    return _compare(longest_gap, a, b)


def _rank(values: dict[int, float], n: int) -> dict[str, Any]:
    top = sorted(values.items(), key=lambda kv: -kv[1])
    rest = [_name(m) for m, _ in top[n:]]
    shown = [_name(m) for m, _ in top[:n]]
    return ans([v for _, v in top[:n]], shown, not_names=[r for r in rest if r not in shown])


def rank_fixes(n: int) -> dict[str, Any]:
    return _rank({m: len(f) for m, f in _by_vessel().items()}, n)


def rank_distance(n: int) -> dict[str, Any]:
    return _rank({m: _track(f) for m, f in _by_vessel().items()}, n)


def rank_gap(n: int) -> dict[str, Any]:
    return _rank({m: max(_gaps(f))[0] for m, f in _by_vessel().items()}, n)


def vessels_with_gap(hours: float) -> dict[str, Any]:
    c = {m: sum(g > hours for g, _ in _gaps(f)) for m, f in _by_vessel().items()}
    yes = [_name(m) for m, k in c.items() if k]
    return ans([], yes, not_names=[_name(m) for m, k in c.items() if not k and _name(m) not in yes])


def fixes_on_day(day: str) -> dict[str, Any]:
    return ans([sum(f["at"].startswith(day) for f in tables()["fixes"])])


def vessels_on_day(day: str) -> dict[str, Any]:
    c = Counter(f["mmsi"] for f in tables()["fixes"] if f["at"].startswith(day))
    return ans(c.values(), [_name(m) for m in c])


def daily(name: str) -> dict[str, Any]:
    c = Counter(f["at"][:10] for f in _fixes(name))
    return ans(c.values(), [name], [_day(_t(d + "T00:00:00Z")) for d in c])


def daily_range(a: str, b: str) -> dict[str, Any]:
    c = Counter(f["at"][:10] for f in tables()["fixes"] if a <= f["at"][:10] <= b)
    return ans(c.values(), [], [_day(_t(d + "T00:00:00Z")) for d in c])


def n_vessels_with_fixes() -> dict[str, Any]:
    return ans([len(_by_vessel())])


def n_fixes() -> dict[str, Any]:
    return ans([len(tables()["fixes"])])


def coverage() -> dict[str, Any]:
    at = [_t(f["at"]) for f in tables()["fixes"]]
    return ans([], [], [_day(min(at)), _day(max(at))])


def active_last_days(days: int) -> dict[str, Any]:
    fx = tables()["fixes"]
    end = max(_t(f["at"]) for f in fx)
    c = Counter(f["mmsi"] for f in fx if _t(f["at"]) >= end - timedelta(days=days))
    top = c.most_common()
    return ans([v for _, v in top[:3]], [_name(m) for m, _ in top[:3]])


def _where(rows: list[dict[str, Any]], cond: dict[str, Any]) -> list[dict[str, Any]]:
    cond = dict(cond)
    if "vessel" in cond:
        cond["vessel_key"] = f"mmsi:{_vessel(cond.pop('vessel'))['mmsi']}"
    return [r for r in rows if all(r.get(k) == v for k, v in cond.items())]


def events(cond: dict[str, Any]) -> dict[str, Any]:
    return ans(
        [len(_where(tables()["events"], cond))], [cond["vessel"]] if "vessel" in cond else []
    )


def events_by(col: str) -> dict[str, Any]:
    c = Counter(e[col] for e in tables()["events"])
    return ans(c.values(), c, code_names=True)


def rank_events(n: int) -> dict[str, Any]:
    return _rank(
        {
            int(k.split(":")[1]): v
            for k, v in Counter(e["vessel_key"] for e in tables()["events"]).items()
        },
        n,
    )


def record(table: str, rid: str) -> dict[str, Any]:
    r = next(x for x in tables()[table] if x["id"] == rid)
    return ans(
        [],
        [r["kind"], r["severity"], _name(int(r["vessel_key"].split(":")[1]))],
        [_day(_t(r["occurred_at"]))],
        code_names=True,
    )


def field(name: str, col: str) -> dict[str, Any]:
    v = _vessel(name)[col]
    return ans([v], [name]) if isinstance(v, int) else ans([], [name, v], values=[v])


def field_missing(name: str, col: str) -> dict[str, Any]:
    assert _vessel(name)[col] is None
    return ans([], [name], state="not_recorded")


def tracked_count(cond: dict[str, Any]) -> dict[str, Any]:
    return ans([len(_where(tables()["vessels"], cond))])


def tracked_extreme(col: str, how: str) -> dict[str, Any]:
    v = (max if how == "max" else min)(tables()["vessels"], key=lambda r: r[col])
    return ans([v[col]], [v["name"]])


def ambiguous(name: str) -> dict[str, Any]:
    hits = [v for v in tables()["vessels"] if v["name"] == name]
    return ans([v["mmsi"] for v in hits], [name], state="clarify")


def unknown_vessel(name: str) -> dict[str, Any]:
    return ans([], [], state="not_found")


def contact(mmsi: int) -> dict[str, Any]:
    r = next(x for x in tables()["area_contacts"] if x["mmsi"] == mmsi)
    return ans([mmsi, r["built"], r["dwt"]], [r["name"]])


def military_contact(mmsi: int) -> dict[str, Any]:
    r = next(x for x in tables()["ais_contacts"] if x["mmsi"] == mmsi)
    return ans([mmsi], [r["name"], r["callsign"]])


def contacts_count(cond: dict[str, Any]) -> dict[str, Any]:
    return ans([len(_where(tables()["area_contacts"], cond))])


def military_count(cond: dict[str, Any]) -> dict[str, Any]:
    return ans([len(_where(tables()["ais_contacts"], cond))])


def sightings_count(cond: dict[str, Any]) -> dict[str, Any]:
    return ans([len(_where(tables()["sightings"], cond))])


def screening_by(col: str) -> dict[str, Any]:
    c = Counter(e[col] for e in tables()["screening"])
    return ans(c.values(), c, code_names=True)


def screening_count(cls: str) -> dict[str, Any]:
    return ans([sum(r["cls"] == cls for r in tables()["screening"])])


# ---- Phase 34 held-out set
def compare_max_speed(a: str, b: str) -> dict[str, Any]:
    return _compare(max_speed, a, b)


def rank_max_speed(n: int) -> dict[str, Any]:
    return _rank(
        {
            m: max(x["sog"] for x in f if x["sog"] is not None)
            for m, f in _by_vessel().items()
            if any(x["sog"] is not None for x in f)
        },
        n,
    )


def fixes_between(a: str, b: str) -> dict[str, Any]:
    return ans([sum(a <= f["at"][:10] <= b for f in tables()["fixes"])])


def events_of_by(name: str, col: str) -> dict[str, Any]:
    c = Counter(e[col] for e in _where(tables()["events"], {"vessel": name}))
    return ans(c.values(), [name, *c], code_names=True)


def tracked_after(year: int) -> dict[str, Any]:
    return ans([sum(v["built"] > year for v in tables()["vessels"])])


def military_by(col: str) -> dict[str, Any]:
    c = Counter(r[col] for r in tables()["ais_contacts"] if r[col])
    return ans(c.values(), c)


def sightings_by(col: str) -> dict[str, Any]:
    c = Counter(r[col] for r in tables()["sightings"] if r[col])
    return ans(c.values(), c)


def _top(rank: str) -> str:
    return str(globals()[rank](1)["names"][0])


def of_top(rank: str, col: str) -> dict[str, Any]:
    """A property of the vessel that leads a ranking."""
    return field(_top(rank), col)


def of_top_value(rank: str, fn: str) -> dict[str, Any]:
    """The leader of a ranking with its value, and another figure of that vessel."""
    return together([globals()[rank](1), globals()[fn](_top(rank))])


def together(truths: list[dict[str, Any]]) -> dict[str, Any]:
    """Everything that an answer to several questions must hold."""
    if len(truths) == 1:
        return truths[0]
    out = ans(
        [n for t in truths for n in t["numbers"]],
        dict.fromkeys(n for t in truths for n in t["names"]),
        [d for t in truths for d in t["dates"]],
    )
    clocks = [t["clock"] for t in truths if t.get("clock")]
    return out | ({"clock": clocks[0]} if clocks else {})


def daily_between(name: str, a: str, b: str) -> dict[str, Any]:
    """Fixes of one vessel in a period."""
    return ans([sum(a <= f["at"][:10] <= b for f in _fixes(name))], [name])


def asks_vessel() -> dict[str, Any]:
    """The question means one vessel and does not say which: asking back is right."""
    return ans(state="asks")


def doc(contains: list[str], file: str) -> dict[str, Any]:
    return ans(state="document", contains=contains, file=file)


def compute(spec: list[Any]) -> dict[str, Any]:
    """Evaluate a ``truth:`` entry."""
    fn = globals()[spec[0]]
    return fn(*spec[1:])


# ---- Phase 34b: one general description of a question, so that its author is free in what to ask
#: table -> (rows, {column a question may use: stored column})
ASKABLE: dict[str, tuple[str, dict[str, str]]] = {
    "positions": ("fixes", {"vessel": "", "date": "at", "speed": "sog"}),
    "tracked_vessels": ("vessels", {
        "name": "name", "flag": "flag", "ship_type": "ship_type", "destination": "destination",
        "origin": "origin_name", "built": "built", "gt": "gt", "dwt": "dwt",
        "bound_for_egypt": "dest_is_egypt", "inside_eez": "inside_eez"}),
    "vessel_events": ("events", {
        "vessel": "", "kind": "kind", "severity": "severity", "date": "occurred_at"}),
    "area_contacts": ("area_contacts", {
        "name": "name", "flag": "flag", "destination": "destination", "built": "built",
        "gt": "gt", "dwt": "dwt", "length": "length", "draught": "draught", "speed": "sog",
        "bound_for_egypt": "dest_is_egypt", "inside_eez": "inside_eez",
        "inside_canal": "inside_canal", "times_observed": "observed_count"}),
    "military_contacts": ("ais_contacts", {
        "name": "name", "navy": "navy", "destination": "destination", "speed": "sog"}),
    "ship_sightings": ("sightings", {
        "ship": "ship", "navy": "navy", "place": "place", "vessel_type": "vessel_type",
        "confidence": "confidence", "date": "seen_at"}),
    "screening": ("screening", {"class": "cls"}),
}  # fmt: skip
_NAME = {"tracked_vessels": "name", "area_contacts": "name", "military_contacts": "name",
         "ship_sightings": "ship", "positions": "vessel", "vessel_events": "vessel"}  # fmt: skip
ISO_FLAGS = {
    "EG": "Egypt", "CM": "Cameroon", "MT": "Malta", "TR": "Turkey", "IN": "India",
    "PA": "Panama", "SA": "Saudi Arabia", "LR": "Liberia", "MH": "Marshall Islands",
    "GR": "Greece",
}  # fmt: skip


def _cell(table: str, col: str, r: dict[str, Any]) -> Any:
    if col == "vessel":
        return _name(int(r["mmsi"] if "mmsi" in r else r["vessel_key"].split(":")[1]))
    if col in ("day", "month"):
        return r[ASKABLE[table][1]["date"]][: 10 if col == "day" else 7]
    v = r[ASKABLE[table][1][col]]
    if col == "date":
        return v[:10]
    if col == "flag":
        return ISO_FLAGS.get(v, v)
    return bool(v) if col in ("bound_for_egypt", "inside_eez", "inside_canal") else v


def _holds(have: Any, op: str, want: Any) -> bool:
    if have is None:
        return False
    if op == "in":
        return have in want
    if op == "between":
        return bool(want[0] <= have <= want[1])
    return bool(
        {"=": have == want, ">": have > want, ">=": have >= want, "<": have < want,
         "<=": have <= want}[op] if op != "=" else have == want
    )  # fmt: skip


def query(spec: dict[str, Any]) -> dict[str, Any]:
    """``{table, ask, column?, by?, top?, hours?, where: [[column, op, value], ..]}``."""
    table, ask = spec["table"], spec["ask"]
    where = spec.get("where") or []
    rows = [
        r
        for r in tables()[ASKABLE[table][0]]
        if all(_holds(_cell(table, c, r), op, v) for c, op, v in where)
    ]
    # the vessels a question names must be named in its answer
    named = [
        n for c, op, v in where if c == "vessel" and op in ("=", "in")
        for n in ([v] if op == "=" else v)
    ]  # fmt: skip
    if ask == "count":
        return ans([len(rows)], named)
    if ask == "count_different":
        got = {_cell(table, spec["column"], r) for r in rows} - {None}
        return ans([len(got)], named)
    if ask == "per":
        c = Counter(_cell(table, spec["by"], r) for r in rows)
        c.pop(None, None)
        if spec["by"] in ("day", "month"):
            days = [_day(_t(f"{d}-01T00:00:00Z"[:20] if len(d) == 7 else f"{d}T00:00:00Z"))
                    for d in c]  # fmt: skip
            if spec["by"] == "month":
                return ans(c.values(), [*named, *c])
            return ans(c.values(), named, days)
        top = c.most_common(spec.get("top") or None)
        return ans([v for _, v in top], dict.fromkeys([*named, *(str(k) for k, _ in top)]))
    if ask == "list":
        return ans([], dict.fromkeys(str(_cell(table, _NAME[table], r)) for r in rows))
    if ask in ("first_date", "last_date"):
        days = sorted(_cell(table, "date", r) for r in rows)
        d = days[0 if ask == "first_date" else -1]
        return ans([], named, [_day(_t(f"{d}T00:00:00Z"))])
    if ask in ("distance", "longest_gap", "gaps_longer_than"):
        numbers = []
        for n in named:
            mine = [r for r in rows if _cell(table, "vessel", r) == n]
            numbers.append(
                _track(mine) if ask == "distance"
                else max(_gaps(mine))[0] if ask == "longest_gap"
                else sum(g > spec["hours"] for g, _ in _gaps(mine))
            )  # fmt: skip
        return ans(numbers, named)
    values = [(_cell(table, spec["column"], r), r) for r in rows]
    values = [(v, r) for v, r in values if v is not None]
    numbers = [v for v, _ in values]
    if ask in ("max", "min"):
        best = (max if ask == "max" else min)(numbers)
        who = {str(_cell(table, _NAME[table], r)) for v, r in values if v == best}
        return ans([best], named or who)
    return ans([sum(numbers) / (len(numbers) if ask == "avg" else 1)], named)
