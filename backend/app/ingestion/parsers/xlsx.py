"""Excel (.xlsx) parser: one unit per sheet holding the raw cell grid.

Merged ranges are expanded (every covered cell gets the merged value), which is what
header detection needs (Phase 2 step 5). Values are cached formula results
(``data_only``); formulas without a cached value are reported as warnings, never guessed.
"""

from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.ingestion.model import Block, ParsedDocument, ParsedUnit


def cell_text(v: Any) -> str:
    """Stable text for a cell value."""
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == time(0) else v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    return str(v).strip()


def parse_xlsx(path: Path) -> ParsedDocument:
    """Parse every visible sheet into a grid unit."""
    wb_values = load_workbook(path, data_only=True)
    wb_formulas = load_workbook(path, data_only=False)
    units: list[ParsedUnit] = []
    warnings: list[str] = []
    for ws in wb_values.worksheets:
        if ws.sheet_state != "visible":
            warnings.append(f"sheet '{ws.title}' is hidden; skipped")
            continue
        grid = [[cell_text(c) for c in row] for row in ws.iter_rows(values_only=True)]
        for rng in ws.merged_cells.ranges:
            v = grid[rng.min_row - 1][rng.min_col - 1] if rng.min_row - 1 < len(grid) else ""
            for r in range(rng.min_row - 1, min(rng.max_row, len(grid))):
                for c in range(rng.min_col - 1, min(rng.max_col, len(grid[r]))):
                    grid[r][c] = v
        fws = wb_formulas[ws.title]
        missing = sum(
            1
            for row in fws.iter_rows()
            for c in row
            if c.data_type == "f" and ws[c.coordinate].value is None
        )
        if missing:
            warnings.append(f"sheet '{ws.title}': {missing} formula cell(s) without cached value")
        # Trim fully empty trailing rows/columns.
        while grid and not any(grid[-1]):
            grid.pop()
        width = max(
            (max((i + 1 for i, v in enumerate(r) if v), default=0) for r in grid), default=0
        )
        grid = [r[:width] for r in grid]
        unit = ParsedUnit(
            kind="sheet",
            sheet=ws.title,
            heading_path=ws.title,
            flags={
                "rtl": bool(ws.sheet_view.rightToLeft),
                "merged_ranges": len(ws.merged_cells.ranges),
            },
        )
        if grid:
            unit.blocks.append(Block(kind="table", rows=grid, header_rows=0))
        units.append(unit)
    return ParsedDocument(units=units, warnings=warnings, engine="openpyxl")
