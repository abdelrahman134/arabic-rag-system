"""table_calc route: text-to-SQL over the tables the user may read (CLAUDE.md §7).

Safety (the SQL comes from an LLM):
* Only tables of **latest** versions of documents the user's roles may read are attached;
  each is exposed as a view named by its registry name. Nothing else exists in the
  connection.
* The query must be one SELECT/WITH statement, contain no forbidden keyword, and reference
  only whitelisted tables (DuckDB's own parser lists the referenced tables).
* External access is disabled after attaching; results are capped at ``ROW_LIMIT`` rows.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import duckdb
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentRole, DocumentVersion, TableRecord
from app.services.storage import Storage
from app.tables.extract import STRUCTURE_MIN, TOTAL_COLUMN
from app.tables.store import _q

ROW_LIMIT = 200
_FORBIDDEN = re.compile(
    r"\b(attach|detach|copy|install|load|pragma|create|insert|update|delete|drop|alter|"
    r"export|import|call|set|reset|checkpoint|vacuum|use|grant|truncate|read_\w+|glob)\b",
    re.IGNORECASE,
)


#: End of the first line of a description: 'from file.pdf, pages 4-5.'
_PAGES = re.compile(r", pages \d+-(\d+)\.$")
_AGGREGATE = re.compile(r"\b(sum|avg|count|min|max|median)\s*\(", re.IGNORECASE)
#: Largest table whose rows are read one by one to count things of a kind.
MAX_JUDGED_ROWS = 200
#: Rows of the table shown below a calculated result.
SHOWN_ROWS = 12


class SQLRejected(ValueError):
    """The generated SQL failed validation."""


@dataclass
class PermittedTable:
    """One table the user may query."""

    name: str  # view name exposed to the LLM (registry name)
    local: str  # table name inside the version's DuckDB file
    version_id: str
    file_name: str
    sheet: str | None
    page: int | None
    schema: str
    structure_score: float | None = None
    total_rows: bool = False
    page_to: int | None = None  # last page of a table over several pages


def permitted_tables(
    session: Session,
    role_ids: list[int],
    version_ids: list[str] | None = None,
    *,
    include_unreliable: bool = False,
) -> list[PermittedTable]:
    """Tables of latest versions readable by ``role_ids`` (optionally of given versions).

    Structurally unreliable tables are excluded unless ``include_unreliable``:
    the caller may still want to know that the question points at one (to fall
    back to text instead of aggregating misaligned values).
    """
    q = (
        select(TableRecord, DocumentVersion)
        .join(DocumentVersion, DocumentVersion.id == TableRecord.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(DocumentRole, DocumentRole.document_id == Document.id)
        .where(
            DocumentVersion.is_latest.is_(True),
            DocumentRole.role_id.in_(role_ids),
            Document.deleted_at.is_(None),  # trashed documents are out of answers at once
            # vessel tables are answered by app.understanding, never by generated SQL
            Document.document_key.not_like("ssb:table:%"),
        )
    )
    if not include_unreliable:
        # Structurally damaged tables (merged years, collapsed rows) must never
        # be aggregated: their values are misaligned even though text exists.
        q = q.where(
            or_(TableRecord.structure_score.is_(None), TableRecord.structure_score >= STRUCTURE_MIN)
        )
    out: dict[str, PermittedTable] = {}
    for t, v in session.execute(q).all():
        if version_ids is not None and str(v.id) not in version_ids:
            continue
        local = t.duckdb_table.split("_", 1)[1]
        out[t.duckdb_table] = PermittedTable(
            t.duckdb_table,
            local,
            str(v.id),
            v.file_name,
            t.sheet,
            t.page,
            t.schema_description.replace(f'Table "{local}"', f'Table "{t.duckdb_table}"', 1),
            t.structure_score,
            f'"{TOTAL_COLUMN}" BOOLEAN: true for totals rows (0)' not in t.schema_description,
            int(m[1]) if (m := _PAGES.search(t.schema_description.split("\n", 1)[0])) else None,
        )
    return list(out.values())


def validate(sql: str, allowed: set[str]) -> str:
    """Return the cleaned query or raise SQLRejected."""
    s = sql.strip().rstrip(";").strip()
    if ";" in s:
        raise SQLRejected("more than one statement")
    if not re.match(r"(?is)^\s*(select|with)\b", s):
        raise SQLRejected("not a SELECT query")
    if m := _FORBIDDEN.search(s):
        raise SQLRejected(f"forbidden keyword: {m.group(1)}")
    try:
        referenced = {t.split(".")[-1].strip('"') for t in duckdb.get_table_names(s)}
    except duckdb.Error as exc:
        raise SQLRejected(f"unparsable SQL: {str(exc)[:200]}") from exc
    if extra := referenced - allowed:
        raise SQLRejected(f"tables not allowed: {sorted(extra)}")
    return s


def invented_constants(sql: str, question: str) -> list[str]:
    """Numbers the query calculates with, or returns, that neither the table nor the user gave.

    The result of the query is the evidence for the answer, so a factor made up by the model
    would look like a fact. Powers of ten (percent, millions) are allowed.
    """
    con = duckdb.connect(":memory:")
    try:
        row = con.execute("SELECT json_serialize_sql(?::VARCHAR)", [sql]).fetchone()
    finally:
        con.close()
    given = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", question.replace(",", ""))}
    found: list[str] = []

    def check(e: Any) -> None:
        while isinstance(e, dict) and e.get("class") == "CAST":
            e = e.get("child")
        if not isinstance(e, dict) or e.get("class") != "CONSTANT":
            return
        text = str((e.get("literal") or {}).get("text", ""))
        if not re.fullmatch(r"\d+(\.\d+)?", text) or re.fullmatch(r"10*(\.0+)?", text):
            return
        if float(text) not in given:
            found.append(text)

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            for e in node.get("select_list") or []:
                check(e)
            if node.get("function_name") in ("*", "/", "//"):
                for x in node.get("arguments") or []:
                    check(x.get("expression"))
            for x in node.values():
                walk(x)

    walk(json.loads(row[0]) if row else None)
    return found


def run_sql(
    storage: Storage, tables: list[PermittedTable], sql: str, question: str
) -> dict[str, Any]:
    """Execute validated SQL over the permitted tables only; return columns and rows."""
    allowed = {t.name for t in tables}
    clean = validate(sql, allowed)
    if made_up := invented_constants(clean, question):
        raise SQLRejected(
            f"the numbers {', '.join(made_up)} are neither in the table nor in the question; "
            "calculate only with table columns"
        )
    if _AGGREGATE.search(clean) and TOTAL_COLUMN not in clean:
        summed = [t.name for t in tables if t.total_rows and t.name in clean]
        if summed:  # a total row would be counted together with the rows it adds up
            raise SQLRejected(f"{summed[0]} has total rows: add WHERE NOT {TOTAL_COLUMN}")
    con = duckdb.connect(":memory:")
    try:
        attached: dict[str, str] = {}
        for t in tables:
            if t.version_id not in attached:
                alias = f"v{len(attached)}"
                db = storage.local_path(_duckdb_key(t.version_id))
                con.execute(f"ATTACH {_q(str(db))} AS {_q(alias)} (READ_ONLY)")
                attached[t.version_id] = alias
            alias = attached[t.version_id]
            con.execute(f"CREATE VIEW {_q(t.name)} AS SELECT * FROM {_q(alias)}.{_q(t.local)}")
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        cur = con.execute(f"SELECT * FROM ({clean}) AS q LIMIT {ROW_LIMIT}")
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchall()
        out: dict[str, Any] = {"sql": clean, "columns": cols, "rows": rows}
        if used := _rows_behind(con, clean):
            every = used.pop("every", None)
            out["used"] = used
            if every is not None:
                out["every"] = every
        return out
    finally:
        con.close()


def _rows_behind(con: duckdb.DuckDBPyConnection, sql: str) -> dict[str, Any] | None:
    """The table rows a calculation was made from: the same query without its calculation.

    Only for one SELECT over one table with GROUP BY or an aggregate; None otherwise.
    ``every``: all rows, when the query only counts them and chooses none.
    """
    if not _AGGREGATE.search(sql):
        return None
    try:
        row = con.execute("SELECT json_serialize_sql(?::VARCHAR)", [sql]).fetchone()
        tree = json.loads(row[0]) if row else {}
        node = tree["statements"][0]["node"]
        if node["type"] != "SELECT_NODE" or node["from_table"]["type"] != "BASE_TABLE":
            return None
        star = con.execute("SELECT json_serialize_sql('SELECT * FROM t')").fetchone()
        assert star is not None
        plain = json.loads(star[0])["statements"][0]["node"]
        only_counts = (
            not node["group_expressions"]
            and len(node["select_list"]) == 1
            and node["select_list"][0].get("function_name") in ("count", "count_star")
            and not node["select_list"][0].get("distinct")
        )
        table = node["from_table"]["table_name"]
        node["select_list"] = plain["select_list"]
        for key in ("group_expressions", "group_sets", "aggregate_handling", "having", "qualify",
                    "modifiers"):  # fmt: skip
            node[key] = plain[key]
        cur = con.execute(
            "SELECT * FROM json_execute_serialized_sql(?::VARCHAR)", [json.dumps(tree)]
        )
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchall()
    except (duckdb.Error, KeyError, IndexError, TypeError):
        return None
    keep = [i for i, c in enumerate(cols) if c != TOTAL_COLUMN]
    more: dict[str, Any] = {}
    if only_counts and 1 < len(rows) <= MAX_JUDGED_ROWS:
        has_total = TOTAL_COLUMN in cols
        where = f" WHERE {_q(TOTAL_COLUMN)} IS NOT TRUE" if has_total else ""
        n = con.execute(f"SELECT count(*) FROM {_q(table)}{where}").fetchone()
        if n and n[0] == len(rows):
            more["every"] = [[r[i] for i in keep] for r in rows]
    return more | {
        "columns": [cols[i] for i in keep],
        "count": len(rows),
        "rows": [[r[i] for i in keep] for r in rows[:SHOWN_ROWS]],
        "values": sorted(  # all numbers the calculation could use, also of rows not shown
            {
                f"{r[i]:g}" if isinstance(r[i], float) else str(r[i])
                for r in rows
                for i in keep
                if isinstance(r[i], int | float) and not isinstance(r[i], bool)
            }
        ),
    }


def _duckdb_key(version_id: str) -> str:
    from uuid import UUID

    from app.ingestion.stages.tables import duckdb_key

    return duckdb_key(UUID(version_id))


def format_result(res: dict[str, Any], max_rows: int = 50) -> str:
    """The result, and below it the rows it was calculated from."""
    text = _result_text(res, max_rows)
    if used := res.get("used"):
        shown = _result_text(used | {"always": True}, max_rows)
        text += f"\nRows used ({used['count']}):\n{shown}"
        if used["count"] > len(used["rows"]):
            text += "\n..."
    if left := res.get("left_out"):
        text += f"\nNot counted, because they are something else: {left} other rows of the table"
    return text


def _result_text(res: dict[str, Any], max_rows: int = 50) -> str:
    """Result table as text for the answer prompt.

    Up to 3 rows are written as ``column = value`` pairs, one row per line, so a column
    named like a value (a year such as "2025") cannot be read as the result itself.
    """
    if len(res["rows"]) <= 3 and not res.get("always"):
        return (
            "\n".join(
                "; ".join(
                    f"{c} = {'' if v is None else v}"
                    for c, v in zip(res["columns"], r, strict=True)
                )
                for r in res["rows"]
            )
            or "(no rows)"
        )
    lines = [" | ".join(str(c) for c in res["columns"])]
    for r in res["rows"][:max_rows]:
        lines.append(" | ".join("" if v is None else str(v) for v in r))
    if len(res["rows"]) > max_rows:
        lines.append(f"... ({len(res['rows'])} rows)")
    return "\n".join(lines)
