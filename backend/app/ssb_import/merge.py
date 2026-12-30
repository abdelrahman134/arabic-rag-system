"""Check the rows of a delivery and merge them into the store. All work is SQL in DuckDB."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from app.ssb_import.config import ADDED, ImportConfig, Table
from app.ssb_import.errors import ImportFailed
from app.ssb_import.history import (
    EARTH_KM,
    GAP_HOURS,
    History,
    State,
    TableState,
    columns,
    quote,
    sources,
)
from app.ssb_import.sources import CSV, Fetched
from app.understanding.layer import DATASETS
from app.understanding.store import _expr

#: a few bad rows never reject a delivery
FEW_BAD = 10
#: an hour without any report counts as a missing delivery when so many were to be expected
EXPECTED = 30
#: AIS writes these numbers for "not available"
NO_SPEED = 102.3


@dataclass
class Counts:
    """What became of the rows of one table."""

    received: int = 0
    added: int = 0
    corrected: int = 0
    repeated: int = 0
    rejected: int = 0
    missing: int = 0  # full copy: rows in use that the copy no longer has
    closed: int = 0
    too_old: int = 0  # for a month whose full detail was removed by the retention period


def _one(con: duckdb.DuckDBPyConnection, sql: str, params: Any = None) -> int:
    row = con.execute(sql, params or []).fetchone()
    return int(row[0] or 0) if row else 0


def _time(name: str, cfg: ImportConfig) -> str:
    c = quote(name)
    if cfg.times == "iso":
        return _expr("time", name)
    unit = 1000.0 if cfg.times == "epoch_ms" else 1.0
    return f"CAST(to_timestamp(TRY_CAST({c} AS DOUBLE) / {unit}) AT TIME ZONE 'UTC' AS TIMESTAMP)"


def stage(
    con: duckdb.DuckDBPyConnection,
    name: str,
    t: Table,
    cfg: ImportConfig,
    got: Fetched,
    now: datetime,
) -> Counts:
    """Table ``s_<name>``: typed rows with ``_why`` (reason to put a row aside) and ``_n``."""
    d = DATASETS[name]
    wanted = {*t.columns.values(), *filter(None, (t.id, t.updated))}
    if t.cursor:
        wanted.add(t.cursor.column)
    lost = sorted(wanted - set(got.columns))
    if got.files and got.columns and lost:
        raise ImportFailed("column_missing", f"{name}: {', '.join(lost)}")
    con.execute(
        f"CREATE OR REPLACE TABLE raw AS SELECT row_number() OVER () AS _n, * FROM {CSV}",
        [[p.as_posix() for p in got.files]],
    )
    typed, bad = [], []
    as_said: list[str] = []  # the text of the source, to see what could not be read
    for field_name, kind in columns(name).items():
        if field_name == "id":
            expr = _expr("text", t.id) if t.id else "NULL"
        elif field_name == "_updated":
            expr = _time(t.updated, cfg) if t.updated else "NULL"
        elif field_name == "vessel_key":
            mmsi = t.columns.get("mmsi", "")
            expr = f"'mmsi:' || regexp_replace({_expr('text', mmsi)}, '^mmsi:', '')"
            expr = expr if mmsi else "NULL"
        elif field_name in t.columns:
            f, src = d.fields[field_name], t.columns[field_name]
            expr = _time(src, cfg) if f.type == "time" else _expr(f.type, src)
            if field_name == "mmsi":
                expr = f"regexp_replace({expr}, '^mmsi:', '')"
            if f.type != "text":
                said = f"nullif(trim(CAST({quote(src)} AS VARCHAR)), '')"
                if field_name == "speed":
                    expr = f"nullif({expr}, {NO_SPEED})"
                    said = f"CASE WHEN TRY_CAST({said} AS DOUBLE) IS DISTINCT FROM {NO_SPEED} "
                    said += f"THEN nullif(trim(CAST({quote(src)} AS VARCHAR)), '') END"
                word = {"time": "date", "flag": "yes/no value"}.get(f.type, "number")
                as_said.append(f"{said} AS {quote('_s_' + field_name)}")
                bad.append((f"{quote('_s_' + field_name)} IS NOT NULL AND "
                            f"{quote(field_name)} IS NULL",
                            f"not a {word}: {field_name}"))  # fmt: skip
        else:
            expr = "NULL"
        typed.append(f"CAST({expr} AS {kind}) AS {quote(field_name)}")
    have = set(d.fields)
    who = "id" if t.id else quote(str(d.vessel_name)) if d.vessel_id is None else "mmsi"
    bad.insert(0, (f"{who} IS NULL", "no record ID" if t.id else "no ship"))
    if name == "positions" or not t.id:
        if d.time and name in ADDED:
            bad.append((f"{quote(d.time)} IS NULL", "no time"))
        if d.vessel_id:
            bad.append(("NOT regexp_full_match(coalesce(mmsi, ''), '\\d{9}')", "MMSI"))
    if d.time and name in ADDED:
        limit = f"TIMESTAMP '{now.replace(tzinfo=None).isoformat(sep=' ')}' + INTERVAL 1 DAY"
        bad.append((f"{quote(d.time)} > {limit} OR {quote(d.time)} < TIMESTAMP '1990-01-01'",
                    "time out of range"))  # fmt: skip
    if "lat" in have:
        bad.append(("abs(lat) > 90 OR abs(lon) > 180 OR (lat IS NULL) <> (lon IS NULL)",
                    "position out of range"))  # fmt: skip
    if "speed" in have:
        bad.append((f"speed < 0 OR speed > {NO_SPEED}", "speed out of range"))
    why = " ".join(f"WHEN {c} THEN '{w.replace(chr(39), '')}'" for c, w in bad)
    hide = f"EXCLUDE ({', '.join(x.rsplit(' AS ', 1)[1] for x in as_said)})" if as_said else ""
    con.execute(
        f"CREATE OR REPLACE TABLE {quote('s_' + name)} AS SELECT * {hide}, CASE {why} END AS _why "
        f"FROM (SELECT _n, {', '.join(typed + as_said)} FROM raw)"
    )
    n = Counts(received=_one(con, "SELECT count(*) FROM raw"))
    n.rejected = _one(con, f"SELECT count(_why) FROM {quote('s_' + name)}")
    return n


def too_bad(n: Counts, cfg: ImportConfig) -> bool:
    """So many bad rows that the whole delivery is in doubt."""
    if not n.rejected:
        return False
    whole = n.rejected == n.received and n.received >= FEW_BAD
    return whole or (n.rejected > FEW_BAD and n.rejected > cfg.max_bad_share * n.received)


def set_aside(con: duckdb.DuckDBPyConnection, name: str, to: Path) -> None:
    """The bad rows as they came, with the reason."""
    to.parent.mkdir(parents=True, exist_ok=True)
    con.execute(
        f"COPY (SELECT s._why AS reason, r.* EXCLUDE (_n) FROM raw r JOIN {quote('s_' + name)} s "
        f"USING (_n) WHERE s._why IS NOT NULL ORDER BY _n) TO '{to.as_posix()}' (FORMAT parquet)"
    )


def highest(con: duckdb.DuckDBPyConnection, name: str, t: Table, cfg: ImportConfig) -> str | None:
    """The highest cursor value among the good rows, to read on from there next time."""
    if t.cursor is None:
        return None
    c = quote(t.cursor.column)
    expr = _time(t.cursor.column, cfg) if t.cursor.kind == "time" else f"TRY_CAST({c} AS HUGEINT)"
    row = con.execute(
        f"SELECT CAST(max({expr}) AS VARCHAR) FROM raw JOIN {quote('s_' + name)} s USING (_n) "
        "WHERE s._why IS NULL"
    ).fetchone()
    return row[0] if row else None


class Merger:
    """Applies checked rows to a new state."""

    def __init__(
        self, con: duckdb.DuckDBPyConnection, history: History, state: State, run: str
    ) -> None:
        """``state`` is changed; its files are written under names of ``run``."""
        self.con, self.h, self.state, self.run = con, history, state, run

    def _copy(self, select: str, relative: str) -> int:
        to = Path(self.h.path(relative))
        to.parent.mkdir(parents=True, exist_ok=True)
        row = self.con.execute(
            f"COPY ({select}) TO '{to.as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
        ).fetchone()
        return int(row[0]) if row else 0

    def _files(self, items: list[str]) -> str:
        return sources(self.h.path(p) for p in items)

    def table(self, name: str, t: Table, cfg: ImportConfig, n: Counts, now: datetime) -> set[str]:
        """Merge ``s_<name>``; returns the months that changed."""
        con, ts = self.con, self.state.tables.setdefault(name, TableState())
        d, cols = DATASETS[name], list(columns(name))
        listed = ", ".join(quote(c) for c in cols)
        vessel = quote(str(d.vessel_name)) if d.vessel_id is None else "mmsi"
        clock = quote(str(d.time))
        key = ["id"] if t.id else [vessel, clock] if name in ADDED else [vessel]
        keys = ", ".join(key)
        same_key = " AND ".join(f"o.{k} = f.{k}" for k in key)
        month = f"coalesce(strftime({clock}, '%Y-%m'), 'none')" if name in ADDED else "'now'"
        version = "_updated" if t.updated else (clock if name not in ADDED else "NULL::TIMESTAMP")
        order = f"{version} DESC NULLS LAST, _n DESC"
        con.execute(
            f"CREATE OR REPLACE TABLE fresh AS SELECT {listed}, {month} AS _month, "
            f"{version} AS _v FROM {quote('s_' + name)} WHERE _why IS NULL "
            f"QUALIFY row_number() OVER (PARTITION BY {keys} ORDER BY {order}) = 1"
        )
        n.repeated = n.received - n.rejected - _one(con, "SELECT count(*) FROM fresh")
        gone = sorted(set(ts.days) - set(ts.files))
        if gone:  # too late: the full detail of these months was removed, only the days are kept
            n.too_old = _one(
                con, "SELECT count(*) FROM fresh WHERE list_contains(?, _month)", [gone]
            )
            con.execute("DELETE FROM fresh WHERE list_contains(?, _month)", [gone])
        empty = f"(SELECT {listed} FROM fresh LIMIT 0)"
        stored = [p for p, _ in ts.files.values()]
        old = self._files(stored) if stored else empty
        near = ""
        if not t.id and name in ADDED:  # the time is part of the key: only that part is read
            lo, hi = con.execute(f"SELECT min({clock}), max({clock}) FROM fresh").fetchone() or (
                None,
                None,
            )
            if lo is not None:
                near = f" WHERE {clock} BETWEEN TIMESTAMP '{lo}' AND TIMESTAMP '{hi}'"
        con.execute(
            f"CREATE OR REPLACE TABLE old AS SELECT {listed}, {month} AS _month, {version} AS _v "
            f"FROM (SELECT * FROM {old}{near}) o WHERE EXISTS "
            f"(SELECT 1 FROM fresh f WHERE {same_key})"
        )
        # "_updated" alone is no change of a record
        what = [quote(c) for c in cols if c != "_updated"]
        differs = f"({', '.join('o.' + c for c in what)}) IS DISTINCT FROM ({', '.join('f.' + c for c in what)})"  # noqa: E501
        later = "(o._v IS NULL OR f._v IS NULL OR f._v >= o._v)"
        con.execute(
            f"CREATE OR REPLACE TABLE changed AS SELECT o.* FROM old o JOIN fresh f ON {same_key} "
            f"WHERE {differs} AND {later}"
        )
        con.execute(
            f"CREATE OR REPLACE TABLE put AS SELECT f.*, "
            f"EXISTS (SELECT 1 FROM changed o WHERE {same_key}) AS _is_change FROM fresh f "
            f"WHERE NOT EXISTS (SELECT 1 FROM old o WHERE {same_key}) "
            f"OR EXISTS (SELECT 1 FROM changed o WHERE {same_key})"
        )
        n.corrected = _one(con, "SELECT count(*) FROM changed")
        total = _one(con, "SELECT count(*) FROM put")
        n.added = total - n.corrected
        n.repeated += _one(con, "SELECT count(*) FROM fresh") - total
        self._missing(name, t, cfg, n, old, listed, same_key)
        out_dates = con.execute(
            "SELECT DISTINCT _month FROM put UNION SELECT DISTINCT _month FROM changed"
        ).fetchall()
        months = {str(r[0]) for r in out_dates}
        if total:
            self._copy(
                f"SELECT {listed}, _is_change FROM put ORDER BY ALL",
                f"archive/{self.run}/{name}.parquet",
            )
        if n.corrected or n.closed:
            at = now.replace(tzinfo=None).isoformat(sep=" ")
            path = f"data/earlier/{self.run}-{name}.parquet"
            self._copy(f"SELECT {listed}, TIMESTAMP '{at}' AS _replaced_at FROM changed", path)
            ts.earlier.append(path)
        for m in sorted(months):
            before = [ts.files[m][0]] if m in ts.files else []
            kept = self._files(before) if before else empty
            path = f"data/{name}/{self.run}-{m}.parquet"
            rows = self._copy(
                f"SELECT {listed} FROM (SELECT {listed} FROM {kept} o WHERE NOT EXISTS "
                f"(SELECT 1 FROM changed f WHERE {same_key}) UNION ALL "
                f"SELECT {listed} FROM put WHERE _month = '{m}') ORDER BY {vessel}, {clock}, id",
                path,
            )
            if rows:
                ts.files[m] = (path, rows)
            else:
                ts.files.pop(m, None)
                Path(self.h.path(path)).unlink()
        now_text = now.replace(tzinfo=None).isoformat(sep=" ")
        if ts.files and months:
            newest = con.execute(
                f"SELECT max({clock}) FROM {self._files([p for p, _ in ts.files.values()])} "
                f"WHERE {clock} <= TIMESTAMP '{now_text}' + INTERVAL 1 DAY"
            ).fetchone()
            ts.until = newest[0].isoformat() if newest and newest[0] else ""
        return months

    def _missing(
        self,
        name: str,
        t: Table,
        cfg: ImportConfig,
        n: Counts,
        old: str,
        listed: str,
        same_key: str,
    ) -> None:
        """A full copy: what is no longer in it."""
        if t.delivery != "full" or not self.state.tables[name].files:
            return
        con = self.con
        in_use = self.state.tables[name].rows
        if _one(con, "SELECT count(*) FROM fresh") < cfg.min_full_share * in_use:
            raise ImportFailed("copy_too_small", name)
        gone = f"FROM {old} o WHERE NOT EXISTS (SELECT 1 FROM fresh f WHERE {same_key})"
        n.missing = _one(con, f"SELECT count(*) {gone}")
        if t.when_missing == "close" and n.missing:
            clock = quote(str(DATASETS[name].time))
            month = f"coalesce(strftime({clock}, '%Y-%m'), 'none')" if name in ADDED else "'now'"
            con.execute(f"INSERT INTO changed SELECT {listed}, {month}, NULL::TIMESTAMP {gone}")
            n.closed = n.missing

    # ------------------------------------------------------------ ships and days
    def days(self, months: set[str]) -> None:
        """Daily summaries of the months that changed, and of later months that they touch."""
        ts = self.state.tables.get("positions")
        if ts is None or not months:
            return
        for m in sorted(set(ts.files) | set(ts.days)):
            if m < min(months):
                continue
            if m not in ts.files:
                if m in months:
                    ts.days.pop(m, None)  # its last row was taken away
                continue  # or the retention period removed the detail: its days stay
            earlier = [ts.days[x] for x in sorted(ts.days) if x < m]
            before = (
                f"SELECT mmsi, last AS time, lat, lon FROM {self._files(earlier)} "
                "QUALIFY row_number() OVER (PARTITION BY mmsi ORDER BY day DESC) = 1"
                if earlier
                else "SELECT NULL::VARCHAR AS mmsi, NULL::TIMESTAMP AS time, NULL::DOUBLE AS lat, "
                "NULL::DOUBLE AS lon WHERE false"
            )
            self.con.execute(f"CREATE OR REPLACE TABLE before AS {before}")
            if m not in months and not self._touched(ts.days.get(m)):
                continue
            path = f"data/days/{self.run}-{m}.parquet"
            self._copy(self._summary(ts.files[m][0]), path)
            ts.days[m] = path

    def _touched(self, days: str | None) -> bool:
        """Did the last report before this month change for any of its ships?"""
        if days is None:
            return True
        return bool(
            _one(
                self.con,
                f"SELECT count(*) FROM (SELECT mmsi, prev_time, prev_lat, prev_lon FROM "
                f"{self._files([days])} QUALIFY row_number() OVER (PARTITION BY mmsi ORDER BY day) "
                f"= 1) a LEFT JOIN before b USING (mmsi) WHERE (a.prev_time, a.prev_lat, "
                f"a.prev_lon) "
                f"IS DISTINCT FROM (b.time, b.lat, b.lon)",
            )
        )

    def _summary(self, month_file: str) -> str:
        rows = (
            f'SELECT mmsi, "time", lat, lon, speed, false AS _b FROM {self._files([month_file])} '
            f'UNION ALL SELECT mmsi, "time", lat, lon, NULL, true FROM before '
            f"WHERE mmsi IN (SELECT mmsi FROM {self._files([month_file])})"
        )
        steps = (
            f"SELECT *, date_diff('second', prev_time, \"time\") / 3600.0 AS h, {KM} AS km, "
            'row_number() OVER (PARTITION BY mmsi, CAST("time" AS DATE), _b ORDER BY "time") AS r '
            'FROM (SELECT *, lag("time") OVER w AS prev_time, lag(lat) OVER w AS prev_lat, '
            f'lag(lon) OVER w AS prev_lon FROM ({rows}) WINDOW w AS (PARTITION BY mmsi ORDER BY "time"))'  # noqa: E501
        )
        return (
            'SELECT mmsi, CAST("time" AS DATE) AS day, count(*) AS n, min("time") AS first, '
            'max("time") AS last, arg_max(struct_pack(v := lat), "time").v AS lat, '
            'arg_max(struct_pack(v := lon), "time").v AS lon, '
            "max(speed) AS speed_max, sum(speed) AS speed_sum, count(speed) AS speed_n, "
            # "_in": the step from the last report of an earlier day
            "sum(km) FILTER (WHERE r > 1) AS km, sum(km) FILTER (WHERE r = 1) AS km_in, "
            "max(prev_time) FILTER (WHERE r = 1) AS prev_time, "
            "max(prev_lat) FILTER (WHERE r = 1) AS prev_lat, "
            "max(prev_lon) FILTER (WHERE r = 1) AS prev_lon, "
            f"count(*) FILTER (WHERE h > {GAP_HOURS}) AS gaps, "
            f'list(struct_pack(a := prev_time, b := "time", h := h) ORDER BY "time") '
            f"FILTER (WHERE h > {GAP_HOURS}) AS gap_list, "
            "max(h) FILTER (WHERE r = 1) AS gap_in, max(h) FILTER (WHERE r > 1) AS gap_max "
            f"FROM ({steps}) WHERE NOT _b GROUP BY 1, 2 ORDER BY 1, 2"
        )

    def silences(self) -> None:
        """Times without a report of any ship although many were to be expected."""
        ts = self.state.tables.get("positions")
        earlier, self.state.silences = self.state.silences, []
        if ts is None or not ts.files:
            return
        rel = self._files([p for p, _ in ts.files.values()])
        rows = self.con.execute(
            "WITH h AS (SELECT date_trunc('hour', \"time\") AS hour, count(*) AS n, "
            f'min("time") AS a, max("time") AS b FROM {rel} GROUP BY 1), '
            "s AS (SELECT hour, a, lag(b) OVER (ORDER BY hour) AS before, "
            "date_diff('hour', lag(hour) OVER (ORDER BY hour), hour) - 1 AS empty, "
            # what was usual in the days before
            "median(n) OVER (ORDER BY hour ROWS BETWEEN 168 PRECEDING AND 1 PRECEDING) AS usual "
            "FROM h) SELECT before, a FROM s WHERE empty >= 1 AND empty * usual >= ? ORDER BY 1",
            [EXPECTED],
        ).fetchall()
        start = self.con.execute(f'SELECT min("time") FROM {rel}').fetchone()
        first = start[0].isoformat() if start and start[0] else ""
        # those of months without full detail can not be found again
        kept = [x for x in earlier if ts.days.keys() - ts.files.keys() and x[1] <= first]
        self.state.silences = kept + [[a.isoformat(), b.isoformat()] for a, b in rows]


KM = (
    "CASE WHEN prev_lat IS NOT NULL THEN "
    f"2 * {EARTH_KM} * asin(sqrt(least(1.0, pow(sin(radians(lat - prev_lat) / 2), 2) + "
    "cos(radians(prev_lat)) * cos(radians(lat)) * pow(sin(radians(lon - prev_lon) / 2), 2)))) END"
)

__all__ = ["Counts", "Merger", "highest", "set_aside", "stage", "too_bad"]
