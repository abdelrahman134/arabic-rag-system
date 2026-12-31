"""Tables stage: typed tables from every sheet / document table into DuckDB + registry."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select

from app.db.models import TableRecord, Unit
from app.ingestion.pipeline import StageContext
from app.services.storage import derived_prefix
from app.tables.extract import (
    TypedTable,
    check_scanned,
    detect_tables,
    schema_description,
    total_mismatches,
)
from app.tables.join import join_pages
from app.tables.store import write_tables


def duckdb_key(version_id: object) -> str:
    """Storage key of a version's DuckDB file."""
    return f"{derived_prefix(version_id)}/tables.duckdb"


def _names(name: str, t: TypedTable, first_data_row: int) -> dict[str, Any]:
    """What chunking and the viewer need to know about a table block."""
    return {
        "table": name,
        "columns": t.columns,
        "cells": t.cells,
        "first_data_row": first_data_row,
        "header_rows": len(t.header_rows),
        "caption": t.caption,
        "structure_score": t.structure_score,
        "structure_flags": t.structure_flags,
    }


class TablesStage:
    """Detects headers/types, writes DuckDB, annotates table blocks with their table name."""

    name = "tables"

    def reset(self, ctx: StageContext) -> None:
        """Drop registry rows; the DuckDB file is rewritten by run()."""
        ctx.session.execute(delete(TableRecord).where(TableRecord.version_id == ctx.version.id))
        ctx.session.flush()

    def run(self, ctx: StageContext) -> None:
        """Process table/chart blocks of readable units."""
        v = ctx.version
        units = ctx.session.scalars(
            select(Unit).where(Unit.version_id == v.id).order_by(Unit.ordinal)
        ).all()
        out: list[tuple[str, TypedTable]] = []
        source_name = v.file_name
        all_blocks = [[dict(b) for b in u.blocks] for u in units]
        chains = join_pages(
            [(u.page, not u.needs_review, b) for u, b in zip(units, all_blocks, strict=True)]
        )
        first = {id(c.parts[0][1]): c for c in chains}
        later = {id(b): c for c in chains for _, b in c.parts[1:]}
        joined_names: dict[int, tuple[str, TypedTable]] = {}
        ctx.stats["tables_over_pages"] += len(chains)
        for u, blocks in zip(units, all_blocks, strict=True):
            if u.needs_review:
                continue  # never build tables from unreadable units
            new_blocks = []
            k = 0
            bad_flags: list[str] = []
            wrong_totals: dict[str, list[str]] = {}
            confirmed: set[str] = set()
            unsure: set[str] = set()
            for b in blocks:
                new_blocks.append(b)
                if b.get("kind") not in ("table", "chart") or not b.get("rows"):
                    continue
                hint = int(b.get("header_rows") or 0)
                if (part_of := later.get(id(b))) is not None:
                    # the rows are in the table of the first page; here only the names
                    if id(part_of) in joined_names:
                        name, t = joined_names[id(part_of)]
                        b["tables"] = [_names(name, t, len(part_of.header))]
                    continue
                chain = first.get(id(b))
                if chain is not None:
                    hint = chain.header_rows
                tables, free_text = detect_tables(
                    chain.grid() if chain else b["rows"], header_rows_hint=hint
                )
                names = []
                for t in tables:
                    k += 1
                    name = f"u{u.ordinal}_t{k}"
                    where = (
                        f"sheet '{u.sheet}'"
                        if u.sheet
                        else f"pages {u.page}-{units[chain.parts[-1][0]].page}"
                        if chain is not None
                        else f"page {u.page}"
                        if u.page
                        else f"slide {u.slide}"
                        if u.slide
                        else u.heading_path or "document"
                    )
                    desc = schema_description(t, name=name, source=f"{source_name}, {where}")
                    ctx.session.add(
                        TableRecord(
                            version_id=v.id,
                            unit_id=u.id,
                            duckdb_table=f"{v.id.hex[:12]}_{name}",
                            sheet=u.sheet,
                            page=u.page,
                            header_rows=len(t.header_rows),
                            columns=[
                                {"name": c, "type": ty}
                                for c, ty in zip(t.columns, t.types, strict=True)
                            ],
                            schema_description=desc,
                            row_count=len(t.rows),
                            structure_score=t.structure_score,
                            structure_flags=t.structure_flags,
                        )
                    )
                    bad_flags.extend(f for f in t.structure_flags if f not in bad_flags)
                    out.append((name, t))
                    if b.get("ocr"):  # a misread digit shows when the column does not add up
                        wrong = total_mismatches(t)
                        if chain is None:
                            good, bad, _rules = check_scanned(b, t)
                            confirmed |= good
                            unsure |= bad
                            wrong = {c: [n for n in ns if n not in good] for c, ns in wrong.items()}
                        wrong_totals |= wrong
                    names.append(_names(name, t, t.first_data_row))
                    if chain is not None:
                        joined_names[id(chain)] = (name, t)
                b["tables"] = names
                for text in free_text:
                    new_blocks.append({"kind": "paragraph", "text": text})
            u.blocks = new_blocks
            if confirmed or unsure:
                flags = dict(u.quality_flags or {})
                before = [
                    n for n in flags.get("uncertain_numbers") or [] if n not in confirmed - unsure
                ]
                flags["uncertain_numbers"] = list(dict.fromkeys([*before, *sorted(unsure)]))
                u.quality_flags = flags
            if wrong_totals:
                flags = dict(u.quality_flags or {})
                known = list(flags.get("uncertain_numbers") or [])
                flags["uncertain_numbers"] = list(
                    dict.fromkeys(known + [n for ns in wrong_totals.values() for n in ns])
                )
                flags["total_mismatch"] = sorted(wrong_totals)
                u.quality_flags = flags
                ctx.stats["tables_total_mismatch"] += len(wrong_totals)
            if bad_flags:
                # The page text may be fine while a table on it is not: flag the unit
                # (shown in admin and in answer warnings) and lower its quality so it
                # is never presented as fully reliable.
                u.quality_flags = {**(u.quality_flags or {}), "table_structure": bad_flags}
                u.quality_score = min(float(u.quality_score or 1.0), 0.49)
                ctx.stats["tables_unreliable"] += 1
        if out:
            write_tables(ctx.storage.local_path(duckdb_key(v.id)), out)
        ctx.stats["tables"] += len(out)
        ctx.session.flush()
