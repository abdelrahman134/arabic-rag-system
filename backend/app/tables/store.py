"""DuckDB storage for extracted tables: one database file per document version.

Per-version files give two properties:
  * permission filtering for text-to-SQL (Phase 4) = attach only the files of versions the
    user may read (read-only), so SQL can never touch other documents' tables;
  * concurrent ingestion workers never compete for one DuckDB writer lock.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

import duckdb

from app.tables.extract import TypedTable


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def write_tables(db_path: Path, tables: Sequence[tuple[str, TypedTable]]) -> None:
    """(Re)create ``db_path`` containing the given tables (name, table)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", ".wal"):
        p = Path(str(db_path) + suffix)
        if p.exists():
            p.unlink()
    con = duckdb.connect(str(db_path))
    try:
        for name, t in tables:
            cols = ", ".join(f"{_q(c)} {ty}" for c, ty in zip(t.columns, t.types, strict=True))
            con.execute(f"CREATE TABLE {_q(name)} ({cols})")
            if t.rows:
                marks = ", ".join("?" for _ in t.columns)
                con.executemany(f"INSERT INTO {_q(name)} VALUES ({marks})", t.rows)
            caption = " | ".join(t.caption)[:1000].replace("'", "''")
            if caption:
                con.execute(f"COMMENT ON TABLE {_q(name)} IS '{caption}'")
    finally:
        con.close()


def connect_readonly(db_paths: Iterable[tuple[str, Path]]) -> duckdb.DuckDBPyConnection:
    """In-memory connection with each version database attached READ_ONLY under an alias."""
    con = duckdb.connect(":memory:")
    for alias, path in db_paths:
        con.execute(f"ATTACH {_q(str(path))} AS {_q(alias)} (READ_ONLY)")
    return con
