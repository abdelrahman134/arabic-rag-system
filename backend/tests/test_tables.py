"""Table detection (layout-agnostic headers, types, totals) and DuckDB storage."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.tables.extract import TOTAL_COLUMN, cell_kind, detect_tables, parse_number
from app.tables.store import connect_readonly, write_tables


def test_multi_row_merged_header_title_and_totals() -> None:
    grid = [
        ["الميزانية (بآلاف الريالات)"] * 5,
        [],
        ["الإدارة", "2026", "2026", "2026", "2026"],
        ["الإدارة", "الربع الأول", "الربع الأول", "الربع الثاني", "الربع الثاني"],
        ["الإدارة", "مخطط", "فعلي", "مخطط", "فعلي"],
        ["المالية", "1,200", "1,150", "900", "950"],
        ["تقنية المعلومات", "٢٠٠٠", "2100", "1800", "1700"],
        ["الإجمالي", "3200", "3250", "2700", "2650"],
    ]
    tables, text = detect_tables(grid)
    t = tables[0]
    assert text == [] and t.caption == ["الميزانية (بآلاف الريالات)"]
    assert t.columns[:3] == ["الإدارة", "2026 / الربع الأول / مخطط", "2026 / الربع الأول / فعلي"]
    assert t.types[:3] == ["VARCHAR", "BIGINT", "BIGINT"] and t.columns[-1] == TOTAL_COLUMN
    assert t.rows[1][:2] == ["تقنية المعلومات", 2000]  # Arabic-Indic digits normalised
    assert [r[-1] for r in t.rows] == [False, False, True] and t.total_rows == 1


def test_text_heavy_rows_with_one_date_column() -> None:
    grid = [["الرقم", "الاسم", "المدينة", "تاريخ التعيين"]] + [
        [f"E-{i}", f"اسم {i}", "الرياض", f"2020-01-{i:02d}"] for i in range(1, 6)
    ]
    t = detect_tables(grid)[0][0]
    assert len(t.header_rows) == 1 and len(t.rows) == 5
    assert t.types[3] == "DATE" and t.rows[0][3] == date(2020, 1, 1)


def test_all_text_table_and_notes() -> None:
    tables, text = detect_tables([["note one"], [], ["أ", "ب"], ["ج", "د"]])
    assert tables[0].columns[:2] == ["أ", "ب"] and tables[0].caption == ["note one"]
    tables, text = detect_tables([["only a note"], [], ["another"]])
    assert tables == [] and text == ["only a note", "another"]


def test_two_tables_separated_by_empty_row() -> None:
    grid = [["a", "n"], ["x", "1"], [], ["b", "m"], ["y", "2"], ["z", "3"]]
    tables, _ = detect_tables(grid)
    assert [len(t.rows) for t in tables] == [1, 2]


@pytest.mark.parametrize(
    ("cell", "kind", "num"),
    [
        ("1,250.00", "number", 1250.0),
        ("12.5%", "number", 12.5),
        ("٣٠", "number", 30),
        ("2026-02-11", "date", None),
        ("C-2026-118", "text", None),
        ("", "empty", None),
    ],
)
def test_cell_kinds(cell: str, kind: str, num: Any) -> None:
    assert cell_kind(cell) == kind and parse_number(cell) == num


def test_duckdb_roundtrip_and_readonly(tmp_path: Path) -> None:
    t = detect_tables([["المدينة", "العدد"], ["الرياض", "5"], ["جدة", "3"], ["الإجمالي", "8"]])[0][
        0
    ]
    db = tmp_path / "v1.duckdb"
    write_tables(db, [("u1_t1", t)])
    con = connect_readonly([("v1", db)])
    total = con.execute(f'SELECT SUM("العدد") FROM v1.u1_t1 WHERE NOT {TOTAL_COLUMN}').fetchone()
    assert total == (8,)
    with pytest.raises(duckdb.Error):
        con.execute("INSERT INTO v1.u1_t1 VALUES ('x', 1, false)")
