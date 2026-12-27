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
