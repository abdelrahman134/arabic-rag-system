"""Read-only DuckDB over the SSB tables the caller may read.

Permission is decided in SQL for every request (:func:`app.ssb.tables.permitted_ssb_tables`);
only the files that query returns are attached, READ_ONLY. A table that is not returned does
not exist for this connection. The name index and distinct values are cached per set of
table versions, never per user.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
from sqlalchemy.orm import Session

from app.services.storage import LocalStorage
from app.understanding.entities import EntityIndex, Identity
from app.understanding.layer import DATASETS, Dataset

_LOCK = threading.Lock()
_CACHE: OrderedDict[tuple[str, ...], tuple[EntityIndex, dict[str, dict[str, list[str]]]]] = (
    OrderedDict()
)


def q(identifier: str) -> str:
    """Quoted identifier (identifiers come from the semantic layer or the registry only)."""
    return '"' + identifier.replace('"', '""') + '"'


@dataclass
class Store:
    """An open connection plus what is known about its tables."""

    con: duckdb.DuckDBPyConnection
    datasets: set[str]
    index: EntityIndex
    #: dataset -> field -> distinct stored values (categorical fields only)
    values: dict[str, dict[str, list[str]]]
    #: dataset -> file name shown as the source
    sources: dict[str, dict[str, str]] = field(default_factory=dict)

    def rows(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        cur = self.con.execute(sql, params or [])
        cols = [d[0] for d in cur.description or []]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def _expr(ftype: str, column: str) -> str:
    c = f"nullif(trim(CAST({q(column)} AS VARCHAR)), '')"
    if ftype == "time":
        return (
            f"CAST(TRY_CAST(replace({c}, 'Z', '+00:00') AS TIMESTAMPTZ) AT TIME ZONE 'UTC' "
            "AS TIMESTAMP)"
        )
    if ftype == "number":
        return f"TRY_CAST({c} AS DOUBLE)"
    if ftype == "integer":
        return f"TRY_CAST(TRY_CAST({c} AS DOUBLE) AS BIGINT)"
    if ftype == "flag":
        return (
            f"CASE WHEN lower({c}) IN ('1','1.0','true','yes') THEN '1' "
            f"WHEN lower({c}) IN ('0','0.0','false','no') THEN '0' END"
        )
    return f"regexp_replace({c}, '^(\\d+)\\.0$', '\\1')"


def _view(con: duckdb.DuckDBPyConnection, d: Dataset, relation: str) -> None:
    """Typed view ``d.name`` with the semantic field names (absent columns are NULL)."""
    have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()}
    cols = []
    for name, f in d.fields.items():
        if name == "mmsi" and "mmsi" not in have and "vessel_key" in have:
            cols.append(
                "nullif(regexp_extract(CAST(vessel_key AS VARCHAR), 'mmsi:(\\d{9})', 1), '')"
                " AS mmsi"
            )
        elif f.column in have:
            cols.append(f"{_expr(f.type, f.column)} AS {q(name)}")
        else:
            cols.append(f"CAST(NULL AS VARCHAR) AS {q(name)}")
    if "id" in have:
        cols.append("CAST(id AS VARCHAR) AS id")
    if "vessel_key" in have or "key" in have:
        cols.append(
            f"CAST({'vessel_key' if 'vessel_key' in have else 'key'} AS VARCHAR) AS vessel_key"
        )
    where = (
        " WHERE coalesce(CAST(is_total_row AS VARCHAR), 'false') IN ('false','0')"
        if ("is_total_row" in have)
        else ""
    )
    # Materialised once per connection: one question scans the table several times.
    con.execute(f"CREATE TEMP TABLE {q(d.name)} AS SELECT {', '.join(cols)} FROM {relation}{where}")


_CATEGORICAL = {
    "kind",
    "severity",
    "class",
    "flag",
    "navy",
    "place",
    "ship_type",
    "vessel_type",
    "theater",
    "confidence",
    "status",
    "destination",
    "dest_port",
    "source",
    "nav_status",
    "origin",
}


def _describe(
    con: duckdb.DuckDBPyConnection, names: set[str]
) -> tuple[EntityIndex, dict[str, Any]]:
    ids: list[Identity] = []
    values: dict[str, dict[str, list[str]]] = {}
    for n in sorted(names):
        d = DATASETS[n]
        values[n] = {
            f: [
                r[0]
                for r in con.execute(
                    f"SELECT CAST({q(f)} AS VARCHAR) v FROM {q(n)} WHERE {q(f)} IS NOT NULL "
                    "GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 300"
                ).fetchall()
            ]
            for f in d.fields
            if f in _CATEGORICAL
        }
        name = q(d.vessel_name) if d.vessel_name else "NULL"
        mmsi = "mmsi" if d.vessel_id else "NULL"
        imo = "imo" if "imo" in d.fields else "NULL"
        ids += [
            Identity(r[0], r[1], r[2], frozenset({n}))
            for r in con.execute(f"SELECT DISTINCT {name}, {mmsi}, {imo} FROM {q(n)}").fetchall()
            if r[0] or r[1]
        ]
    index = EntityIndex(ids)
    index.values = values
    return index, values


def _open(
    con: duckdb.DuckDBPyConnection,
    relations: dict[str, str],
    key: tuple[str, ...] | None,
    sources: dict[str, dict[str, str]],
) -> Store:
    for name, rel in relations.items():
        _view(con, DATASETS[name], rel)
    names = set(relations)
    known = None
    if key is not None:
        with _LOCK:
            known = _CACHE.get(key)
    if known is None:
        known = _describe(con, names)
        if key is not None:
            with _LOCK:
                _CACHE[key] = known
                while len(_CACHE) > 8:
                    _CACHE.popitem(last=False)
    return Store(con, names, known[0], known[1], sources)


@contextmanager
def open_store(session: Session, roles: list[int], storage: LocalStorage) -> Iterator[Store]:
    """Store over exactly the SSB tables ``roles`` may read."""
    from app.ssb.tables import permitted_ssb_tables

    by_key = {d.document_key: d.name for d in DATASETS.values()}
    con = duckdb.connect(":memory:")
    try:
        relations: dict[str, str] = {}
        sources: dict[str, dict[str, str]] = {}
        versions = []
        for i, t in enumerate(permitted_ssb_tables(session, roles, storage)):
            name = by_key.get(t.document_key)
            if name is None or name in relations:
                continue
            con.execute(f"ATTACH {q(Path(t.path).as_posix())} AS v{i} (READ_ONLY)")
            relations[name] = f"v{i}.{q(t.local_table)}"
            versions.append(f"{name}:{t.version_id}")
            sources[name] = {
                "file_name": t.file_name,
                "version_id": t.version_id,
                "document_id": t.document_id,
            }
        store = _open(con, relations, tuple(sorted(versions)), sources)
        con.execute("SET enable_external_access=false")
        yield store
    finally:
        con.close()


@contextmanager
def store_from_rows(tables: dict[str, list[dict[str, Any]]]) -> Iterator[Store]:
    """Store over in-memory rows keyed by dataset name (tests)."""
    con = duckdb.connect(":memory:")
    try:
        relations = {}
        for name, rows in tables.items():
            cols = list(dict.fromkeys(k for r in rows for k in r))
            con.execute(
                f"CREATE TABLE {q('raw_' + name)} ({', '.join(q(c) + ' VARCHAR' for c in cols)})"
            )
            marks = ", ".join("?" * len(cols))
            con.executemany(
                f"INSERT INTO {q('raw_' + name)} VALUES ({marks})",
                [[None if r.get(c) is None else str(r[c]) for c in cols] for r in rows],
            )
            relations[name] = q("raw_" + name)
        yield _open(con, relations, None, {n: {"file_name": f"{n}.csv"} for n in relations})
    finally:
        con.close()
