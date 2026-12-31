"""Text-to-SQL over the tables of permitted documents."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.generation.answer_types import Answer, SourceRef
from app.generation.checks import _json_part
from app.generation.table_sql import (
    PermittedTable,
    SQLRejected,
    format_result,
    permitted_tables,
    run_sql,
)
from app.retrieval.search import Retriever
from app.services.storage import Storage
from app.tables.extract import STRUCTURE_MIN


def _doc_of(res: Any, version_id: str) -> str:
    return next((h.document_id for h in res.hits if h.version_id == version_id), "")


#: Tables whose description is compared with the question (nearest passages first).
MAX_COMPARED = 24
#: Rows read in one call, and counted rows shown below the answer.
ROWS_AT_ONCE = 60
SHOWN_COUNTED = 40
#: Tables offered to the SQL step.
MAX_OFFERED = 3
_PAGE = re.compile(r"\b(?:page|p\.|صفحة|ص)\s*(\d{1,4})")
#: Column names of a query result that hold vessel identifiers.
ID_COLUMN = re.compile(r"mmsi|imo|identifier|vessel_key|vessel_id", re.IGNORECASE)


def _on_page(tb: PermittedTable, page: int | None) -> bool:
    return bool(tb.page and page) and tb.page <= page <= (tb.page_to or tb.page)  # type: ignore[operator]


def rank_tables(
    tables: list[PermittedTable],
    question: str,
    score: Callable[[str, list[str]], list[float]] | None,
) -> list[tuple[float, PermittedTable]]:
    """Tables by how well their description answers the question, best first.

    The reranker reads the question and the description (file, sheet, columns, example
    values), so an Arabic question finds an English table. A table on a page or sheet that the
    question names comes before all others.
    """
    if not tables:
        return []
    pages = {int(p) for p in _PAGE.findall(question)}
    low = question.lower()

    def named(tb: PermittedTable) -> bool:
        on_page = any(_on_page(tb, p) for p in pages)
        return on_page or bool(tb.sheet and f" {tb.sheet.lower()} " in f" {low} ")

    pool = sorted(tables, key=lambda tb: not named(tb))[:MAX_COMPARED]
    texts = [f"{tb.file_name} {tb.sheet or ''}\n{tb.schema}"[:1500] for tb in pool]
    scores = score(question, texts) if score is not None else [0.0] * len(pool)
    order = sorted(range(len(pool)), key=lambda i: (not named(pool[i]), -scores[i], i))
    return [(scores[i], pool[i]) for i in order]


def _sql_result_useful(result: dict[str, Any]) -> bool:
    """The query returned at least one value."""
    return any(v not in (None, "") for row in result.get("rows") or [] for v in row)


def _rows_entity_ok(question: str, result: dict[str, Any]) -> bool:
    """True when every identifier row belongs to the entity the question names.

    A vessel-specific question answered by SQL must not include other vessels'
    rows. Only explicit identifiers (9-digit MMSI, 7-digit IMO) are checked:
    name matching is the SSB identity layer's job and must not be guessed here.
    Rows with no identifier column cannot be judged and are left to the SQL.
    """
    id_re = re.compile(r"\b\d{9}\b|\b\d{7}\b")
    asked = set(id_re.findall(question or ""))
    if not asked:
        return True
    columns = [str(c) for c in result.get("columns") or []]
    rows = result.get("rows") or []
    id_cols = [i for i, c in enumerate(columns) if ID_COLUMN.search(c)]
    if not id_cols:
        # No named identifier column: check values that look like identifiers.
        id_cols = [
            i
            for i in range(len(columns))
            if any(id_re.fullmatch(str(row[i])) for row in rows if row[i] not in (None, ""))
        ]
    if not id_cols:
        return True
    seen: set[str] = set()
    for row in rows:
        for i in id_cols:
            value = str(row[i] or "")
            for found in id_re.findall(value):
                seen.add(found)
    return bool(seen) and seen <= asked


class TableLane:
    """Questions that need a calculation over the rows of a document's table."""

    settings: Any
    stats: Counter[str]
    storage: Storage
    retriever: Retriever
    session_factory: Callable[[], Session]
    _call: Callable[..., tuple[str | None, str | None]]
    _fact: Callable[..., Answer]
    _generate: Callable[..., Answer]
    _ask_json: Callable[..., str | None]
    prompts: dict[str, Any]

    def _counted(self, question: str, result: dict[str, Any]) -> dict[str, Any]:
        """A count of all rows counts only the rows of the asked kind.

        A table may also hold a legend, headings or other things. The model names the rows that
        are something else; the counting is done here, and the counted rows are shown.
        """
        rows = result.pop("every", None)
        if not rows:
            return result
        other: set[int] = set()
        for start in range(0, len(rows), ROWS_AT_ONCE):
            part = rows[start : start + ROWS_AT_ONCE]
            raw = self._ask_json(
                self.prompts["rows"],
                {
                    "question": question,
                    "columns": " | ".join(result["used"]["columns"]),
                    "rows": "\n".join(
                        f"{i}. " + " | ".join("" if v is None else str(v)[:200] for v in r)
                        for i, r in enumerate(part, start + 1)
                    ),
                },
            )
            try:
                said = [int(n) for n in json.loads(raw or "")["other"]]
            except (ValueError, KeyError, TypeError):
                return result
            other |= {n for n in said if start < n <= start + len(part)}
        if not other or len(other) == len(rows):  # nothing left is no answer: count all, shown
            return result
        self.stats["count_without_other_rows"] += 1
        kept = [r for i, r in enumerate(rows, 1) if i not in other]
        return result | {
            "rows": [[len(kept)]],
            "used": result["used"] | {"count": len(kept), "rows": kept[:SHOWN_COUNTED]},
            "left_out": len(other),
        }

    def _table_calc(
        self,
        question: str,
        standalone: str,
        lang: str,
        roles: list[int],
        t: dict[str, float],
        documents: list[str] | None = None,
        agreed: bool = True,
        otherwise: Callable[..., Answer] | None = None,
    ) -> Answer:
        """``documents``: only tables of these. ``agreed``: both readings of the question see a
        calculation; otherwise a table must also be a sure match, or the text answers
        (``otherwise``: the way it is read then)."""
        t0 = time.perf_counter()
        only: dict[str, Any] = {} if documents is None else {"documents": documents}
        res = self.retriever.search(standalone, roles, top_k=8, **only)
        versions = list(dict.fromkeys(h.version_id for h in res.hits))[:3]
        with self.session_factory() as s:
            found = permitted_tables(s, roles, versions or None, include_unreliable=True)
            if not found and documents is None:
                found = permitted_tables(s, roles, include_unreliable=True)
        where = {v: i for i, v in enumerate(versions)}
        units = {(h.version_id, h.page, h.sheet) for h in res.hits}
        found.sort(
            key=lambda tb: (
                not any(
                    v == tb.version_id
                    and sheet == tb.sheet
                    and (page == tb.page or _on_page(tb, page))
                    for v, page, sheet in units
                ),
                where.get(tb.version_id, 99),
            )
        )
        reranker = self.retriever.reranker
        ranked = rank_tables(found, standalone, reranker.score if reranker else None)
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        best = ranked[0][1] if ranked else None
        if best is not None and (best.structure_score or 1.0) < STRUCTURE_MIN:
            # The question's table is damaged: answer from text (with its warning).
            self.stats["table_calc_unreliable_table"] += 1
            return self._fact(question, standalone, lang, roles, t, documents=documents)
        sure = self.settings.retrieval.rerank_sure_score
        if not agreed and reranker is not None and (not ranked or ranked[0][0] < sure):
            way = otherwise or self._fact
            return way(question, standalone, lang, roles, t, documents=documents)
        # Only the best-ranked tables are offered AND executable: the SQL validator
        # then rejects a query against any other table instead of accepting a
        # confident answer from the wrong one.
        tables = [tb for _, tb in ranked if (tb.structure_score or 1.0) >= STRUCTURE_MIN]
        tables = tables[:MAX_OFFERED]
        if not tables:
            return self._fact(question, standalone, lang, roles, t, documents=documents)
        schemas = "\n\n".join(tb.schema for tb in tables)
        error = ""
        t0 = time.perf_counter()
        for _attempt in range(2):
            text, _ = self._call(
                "sql", {"question": standalone, "schemas": schemas, "error": error}
            )
            if not text:
                break
            try:
                data = json.loads(_json_part(text))
                result = run_sql(
                    self.storage, tables, str(data.get("sql", "")), f"{question} {standalone}"
                )
            except (json.JSONDecodeError, SQLRejected, Exception) as exc:
                error = f"The previous query failed: {str(exc)[:300]}. Write a corrected query."
                self.stats["sql_failures"] += 1
                continue
            t["sql"] = (time.perf_counter() - t0) * 1000
            if not _sql_result_useful(result):
                # Valid SQL over the wrong table (or an empty/placeholder result) is not
                # an answer: fall through to text retrieval instead of saying "not found".
                self.stats["sql_unused_result"] += 1
                break
            result = self._counted(standalone, result)
            used = [tb for tb in tables if tb.name in result["sql"]] or tables[:1]
            tb = used[0]
            if not _rows_entity_ok(standalone, result):
                # The query returned rows for a different vessel/entity than the
                # one named in the question: an unrelated row is not evidence.
                error = (
                    "The query returned rows for a different vessel or entity than "
                    "the one asked about. Filter the table by the requested MMSI/IMO "
                    "identifier."
                )
                self.stats["sql_entity_rejected"] += 1
                continue
            src = SourceRef(
                1,
                "sql",
                tb.file_name,
                tb.version_id,
                _doc_of(res, tb.version_id),
                page=tb.page,
                page_to=tb.page_to,
                sheet=tb.sheet,
                text=f"Query: {result['sql']}\nResult:\n{format_result(result)}",
                calculated_from=(result.get("used") or {}).get("values") or [],
            )
            a = self._generate(question, standalone, lang, "table_calc", [src], t)
            a.sql = result["sql"]
            return a
        t["sql"] = (time.perf_counter() - t0) * 1000
        self.stats["sql_fallback_to_fact"] += 1
        a = self._fact(question, standalone, lang, roles, t, documents=documents)
        a.route = "table_calc->fact"
        return a
