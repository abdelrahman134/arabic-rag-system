"""Known answers of the Phase 35 questions, calculated twice: in plain Python and in SQL.

A question is described by ``{table, ask, column?, by?, top?, having?, hours?, where}``. A key
that an ``ask`` does not use is an error (four expected answers of Phase 34b were wrong because
such a key was ignored). No application code is imported.
"""

from __future__ import annotations

import json
import tempfile
from collections import Counter
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

import duckdb

from eval.ssb.synthetic import truth as T

#: table -> (raw table, {askable column: raw column})
ASKABLE = {t: (raw, cols) for t, (raw, cols) in T.ASKABLE.items() if t != "screening"}
NAME = T._NAME
YES_NO = ("bound_for_egypt", "inside_eez", "inside_canal")
NUMBER = ("speed", "built", "gt", "dwt", "length", "draught", "times_observed")
#: what may be added up
ADDS_UP = ("gt", "dwt")
OPS = ("=", "!=", ">", ">=", "<", "<=", "in", "not_in", "between")
#: ask -> (keys it needs, keys it may have)
ASKS: dict[str, tuple[set[str], set[str]]] = {
    "count": (set(), set()),
    "count_different": ({"column"}, set()),
    "per": ({"by"}, {"top", "having"}),
    "list": (set(), set()),
    "max": ({"column"}, set()),
    "min": ({"column"}, set()),
    "avg": ({"column"}, set()),
    "sum": ({"column"}, set()),
    "which_max": ({"column"}, set()),
    "which_min": ({"column"}, set()),
    "top": ({"column", "top"}, set()),
    "first_date": (set(), set()),
    "last_date": (set(), set()),
    "distance": (set(), set()),
    "longest_gap": (set(), set()),
    "gaps_longer_than": ({"hours"}, set()),
}
Key = tuple[Any, ...]


class Bad(ValueError):
    """The description cannot be answered as it stands."""


def validate(s: dict[str, Any]) -> None:
    table, ask = s["table"], s["ask"]
    if table not in ASKABLE or ask not in ASKS:
        raise Bad("unknown table or ask")
    cols = ASKABLE[table][1]
    need, may = ASKS[ask]
    keys = set(s) - {"table", "ask", "where"}
    if keys - need - may or need - keys:
        raise Bad(f"keys {sorted(keys)}")
    if ask == "per" and "top" in s and "having" in s:
        raise Bad("top and having")
    col = s.get("column")
    if ask == "count_different":
        if col not in cols and not (col in ("day", "month") and "date" in cols):
            raise Bad("column")
        if col in NUMBER or col in YES_NO or col == "date":
            raise Bad("column")
    elif col is not None and (col not in cols or col not in NUMBER):
        raise Bad("column")
    if ask == "sum" and col not in ADDS_UP:
        raise Bad("does not add up")
    if "by" in s:
        by = s["by"]
        if by not in cols and not (by in ("day", "month") and "date" in cols):
            raise Bad("by")
        if by in NUMBER or by in YES_NO or by == "date" or by == "name":
            raise Bad("by")
    if ask in ("first_date", "last_date") and "date" not in cols:
        raise Bad("date")
    if ask in ("distance", "longest_gap", "gaps_longer_than"):
        named = [w for w in s.get("where") or [] if w[0] == "vessel" and w[1] == "="]
        if table != "positions" or len(named) != 1 or len(s["where"]) != 1:
            raise Bad("one vessel")
    if "having" in s and (len(s["having"]) != 2 or s["having"][0] not in (">", ">=")):
        raise Bad("having")
    seen = set()
    for c, op, v in s.get("where") or []:
        if c not in cols or op not in OPS or (c, op) in seen:
            raise Bad("condition")
        seen.add((c, op))
        many = op in ("in", "not_in", "between")
        if many != isinstance(v, list) or (op == "between" and len(v) != 2):
            raise Bad("condition value")
        for x in v if many else [v]:
            if c in YES_NO and (not isinstance(x, bool) or op != "="):
                raise Bad("yes/no")
            if c in NUMBER and (isinstance(x, bool) or not isinstance(x, (int, float))):
                raise Bad("number")
            if c not in NUMBER and c not in YES_NO:
                if not isinstance(x, str):
                    raise Bad("text")
                if c != "date" and op not in ("=", "!=", "in", "not_in"):
                    raise Bad("order of text")
                if c != "date" and x not in values(table, c):
                    raise Bad(f"value {x}")


@cache
def values(table: str, col: str) -> frozenset[Any]:
    rows = T.tables()[ASKABLE[table][0]]
    return frozenset(T._cell(table, col, r) for r in rows) - {None}


# ---------------------------------------------------------------- 1: Python
def _holds(have: Any, op: str, want: Any) -> bool:
    if have is None:
        return False
    if op == "!=":
        return bool(have != want)
    if op == "not_in":
        return have not in want
    return T._holds(have, op, want)


def _agg_name(table: str) -> str:
    return NAME[table]


def in_python(s: dict[str, Any]) -> Key:
    t, ask = s["table"], s["ask"]
    rows = [
        r
        for r in T.tables()[ASKABLE[t][0]]
        if all(_holds(T._cell(t, c, r), op, v) for c, op, v in s.get("where") or [])
    ]
    if not rows and ask != "count":
        raise Bad("no rows")
    if ask == "count":
        return ("number", float(len(rows)))
    if ask == "count_different":
        return (
            "number",
            float(len({T._cell(t, s["column"], r) for r in rows} - {None})),
        )
    if ask == "per":
        c = Counter(T._cell(t, s["by"], r) for r in rows)
        c.pop(None, None)
        got = sorted(c.items(), key=lambda x: (-x[1], str(x[0])))
        if "having" in s:
            got = [x for x in got if T._holds(x[1], *s["having"])]
        if "top" in s:
            if len(got) <= s["top"] or got[s["top"] - 1][1] == got[s["top"]][1]:
                raise Bad("tie or no more than top")
            got = got[: s["top"]]
        return ("pairs", tuple(sorted((str(a), float(b)) for a, b in got)))
    if ask == "list":
        return ("names", tuple(sorted({str(T._cell(t, NAME[t], r)) for r in rows})))
    if ask in ("first_date", "last_date"):
        days = [T._cell(t, "date", r) for r in rows]
        return ("date", (min if ask == "first_date" else max)(days))
    if ask in ("distance", "longest_gap", "gaps_longer_than"):
        if ask == "distance":
            return ("number", round(T._track(rows), 4))
        gaps = [g for g, _ in T._gaps(rows)]
        if ask == "longest_gap":
            return ("number", round(max(gaps), 4))
        return ("number", float(sum(g > s["hours"] for g in gaps)))
    pairs = [(T._cell(t, s["column"], r), str(T._cell(t, NAME[t], r))) for r in rows]
    pairs = [p for p in pairs if p[0] is not None]
    if not pairs:
        raise Bad("no values")
    nums = [p[0] for p in pairs]
    if ask in ("max", "min"):
        return ("number", float(max(nums) if ask == "max" else min(nums)))
    if ask in ("avg", "sum"):
        return ("number", round(sum(nums) / (len(nums) if ask == "avg" else 1), 4))
    if ask == "top":
        best: dict[str, float] = {}
        for v, n in pairs:
            best[n] = max(best.get(n, v), v)
        high = sorted(best.items(), key=lambda x: -x[1])
        if len(high) <= s["top"] or high[s["top"] - 1][1] == high[s["top"]][1]:
            raise Bad("tie or no more than top")
        return ("pairs", tuple(sorted((a, float(b)) for a, b in high[: s["top"]])))
    edge = max(nums) if ask == "which_max" else min(nums)
    who = {n for v, n in pairs if v == edge}
    if len(who) != 1:
        raise Bad("tie")
    return ("names", tuple(who))


# ---------------------------------------------------------------- 2: SQL over the raw rows
#: (raw table, name expression, vessel key for "different"); written apart from truth.ASKABLE
_FROM = {
    "positions": '(SELECT f.*, f."at" AS at_time, v.name AS vname, f.mmsi AS vid FROM fixes f JOIN vessels v USING (mmsi))',
    "vessel_events": "(SELECT e.*, v.name AS vname, v.mmsi AS vid FROM events e JOIN vessels v "
    "ON e.vessel_key = 'mmsi:' || v.mmsi)",
    "tracked_vessels": "(SELECT *, name AS vname, mmsi AS vid FROM vessels)",
    "area_contacts": "(SELECT *, name AS vname, mmsi AS vid FROM area_contacts)",
    "military_contacts": "(SELECT *, name AS vname, mmsi AS vid FROM ais_contacts)",
    "ship_sightings": "(SELECT *, ship AS vname, ship AS vid FROM sightings)",
}
_WHEN = {
    "positions": "at_time",
    "vessel_events": "occurred_at",
    "ship_sightings": "seen_at",
}
_SQL = {
    "speed": "sog", "bound_for_egypt": "dest_is_egypt = 1", "inside_eez": "inside_eez = 1",
    "inside_canal": "inside_canal = 1", "times_observed": "observed_count",
    "origin": "origin_name", "name": "vname", "vessel": "vname", "ship": "vname",
}  # fmt: skip
_ISO = "(CASE flag " + " ".join(
    f"WHEN '{a}' THEN '{b}'" for a, b in T.ISO_FLAGS.items()
)
_ISO += " ELSE flag END)"


@lru_cache(maxsize=1)
def _db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")  # days are UTC days, on every computer
    with tempfile.TemporaryDirectory() as d:
        for n, rows in T.tables().items():
            if n.startswith("_"):
                continue
            p = Path(d) / f"{n}.json"
            p.write_text("\n".join(json.dumps(r) for r in rows), "utf-8")
            con.execute(
                f"CREATE TABLE {n} AS SELECT * FROM read_json('{p}', format='newline_delimited',"
                " sample_size=-1)"
            )
    return con


def _col(t: str, c: str) -> str:
    if c in ("date", "day"):
        return f"substr(CAST({_WHEN[t]} AS VARCHAR), 1, 10)"
    if c == "month":
        return f"substr(CAST({_WHEN[t]} AS VARCHAR), 1, 7)"
    if c == "flag":
        return _ISO
    return _SQL.get(c, c)


def in_sql(s: dict[str, Any]) -> Key:
    t, ask = s["table"], s["ask"]
    where, args = ["1=1"], []
    for c, op, v in s.get("where") or []:
        e = _col(t, c)
        if op == "between":
            where.append(f"({e}) BETWEEN ? AND ?")
            args += v
        elif op in ("in", "not_in"):
            where.append(
                f"({e}) {'NOT ' * (op == 'not_in')}IN ({','.join('?' * len(v))})"
            )
            args += v
        elif c in YES_NO:
            where.append(e if v else f"NOT ({e})")
        else:
            where.append(f"({e}) {op} ?")
            args.append(v)
    rel = f"(SELECT * FROM {_FROM[t]} WHERE {' AND '.join(where)})"

    def q(sql: str) -> list[tuple[Any, ...]]:
        return _db().execute(sql, args).fetchall()

    if ask == "count":
        return ("number", float(q(f"SELECT count(*) FROM {rel}")[0][0]))
    if ask == "count_different":
        e = "vid" if s["column"] in ("vessel", "ship", "name") else _col(t, s["column"])
        return ("number", float(q(f"SELECT count(DISTINCT {e}) FROM {rel}")[0][0]))
    if ask == "per":
        by = s["by"]
        key = "vname, vid" if by in ("vessel", "ship") else f"{_col(t, by)}, 0"
        sql = (
            f"SELECT {key.split(', 0')[0].split(', vid')[0]} k, count(*) n FROM {rel} "
        )
        sql += f"GROUP BY {key.replace(', 0', '')} HAVING k IS NOT NULL"
        if "having" in s:
            sql += f" AND n {s['having'][0]} {float(s['having'][1])}"
        sql += " ORDER BY n DESC" + (f" LIMIT {s['top']}" if "top" in s else "")
        return ("pairs", tuple(sorted((str(a), float(b)) for a, b in q(sql))))
    if ask == "list":
        rows = q(f"SELECT vname FROM {rel} GROUP BY vname, vid")
        return ("names", tuple(sorted(r[0] for r in rows)))
    if ask in ("first_date", "last_date"):
        f = "min" if ask == "first_date" else "max"
        return ("date", q(f"SELECT {f}({_col(t, 'date')}) FROM {rel}")[0][0])
    if ask in ("distance", "longest_gap", "gaps_longer_than"):
        rad = "radians"
        steps = (
            "SELECT epoch(CAST(at_time AS TIMESTAMP)) - epoch(CAST(lag(at_time) OVER w AS TIMESTAMP)) dt, "
            f"{rad}(lat) a2, {rad}(lon) o2, {rad}(lag(lat) OVER w) a1, {rad}(lag(lon) OVER w) o1 "
            f"FROM {rel} WINDOW w AS (ORDER BY at_time)"
        )
        if ask == "distance":
            h = "pow(sin((a2-a1)/2),2)+cos(a1)*cos(a2)*pow(sin((o2-o1)/2),2)"
            d = f"SELECT sum(6371.0088*2*atan2(sqrt({h}),sqrt(1-({h})))) FROM ({steps})"
            return ("number", round(q(d)[0][0], 4))
        if ask == "longest_gap":
            return (
                "number",
                round(q(f"SELECT max(dt)/3600.0 FROM ({steps})")[0][0], 4),
            )
        return (
            "number",
            float(
                q(f"SELECT count(*) FROM ({steps}) WHERE dt > {s['hours'] * 3600}")[0][
                    0
                ]
            ),
        )
    c = _col(t, s["column"])
    if ask in ("max", "min", "avg", "sum"):
        return ("number", round(float(q(f"SELECT {ask}({c}) FROM {rel}")[0][0]), 4))
    if ask == "top":
        rows = q(f"SELECT vname, max({c}) m FROM {rel} GROUP BY vname, vid HAVING m IS NOT NULL "
                 f"ORDER BY m DESC LIMIT {s['top']}")  # fmt: skip
        return ("pairs", tuple(sorted((a, float(b)) for a, b in rows)))
    way = "DESC" if ask == "which_max" else "ASC"
    return (
        "names",
        (
            q(
                f"SELECT vname FROM {rel} WHERE {c} IS NOT NULL ORDER BY {c} {way} LIMIT 1"
            )[0][0],
        ),
    )


def answer(s: dict[str, Any]) -> Key:
    """The answer on which both calculations agree."""
    validate(s)
    a, b = in_python(s), in_sql(s)
    if a[0] != b[0] or (abs(a[1] - b[1]) > 0.002 if a[0] == "number" else a[1] != b[1]):
        raise Bad(f"the two calculations differ: {a} {b}")
    return a


def expected(s: dict[str, Any]) -> dict[str, Any]:
    """What a correct answer must hold, for :mod:`eval.phase35.score`."""
    kind, v = answer(s)
    out: dict[str, Any] = {
        "state": "answer",
        "numbers": [],
        "names": [],
        "dates": [],
        "pairs": [],
    }
    column = s.get("by") or NAME.get(s["table"], "")
    if kind == "number":
        out["numbers"] = [v]
    elif kind == "date":
        out["dates"] = [v]
    elif kind == "names":
        out["names"] = list(v)
    else:
        out["pairs"] = [list(p) for p in v]
        # "the three ships with the highest deadweight": naming them is enough
        if s["ask"] == "top":
            out["names"], out["pairs"] = [a for a, _ in v], []
    if s["ask"] == "per" and s.get("top") == 1:
        out["lead"] = (
            True  # "which is the most common": named first; the others may follow
        )
    elif kind in ("names", "pairs") and column not in ("day", "month"):
        shown = {str(x) for x in (*out["names"], *(a for a, _ in out["pairs"]))}
        said = {
            str(x)
            for _, _, w in s.get("where") or []
            for x in (w if isinstance(w, list) else [w])
        }
        out["not_names"] = sorted(
            str(x) for x in values(s["table"], column) - shown - said
        )
    return out
