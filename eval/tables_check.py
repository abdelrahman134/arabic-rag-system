"""Excel/CSV -> DuckDB check: recompute the test set's calculation answers with SQL over the
tables produced by the production parsers + table detection, and compare them with the
values the corpus generator computed from its raw data (manifest.computed).

Run: ``python -m eval.tables_check --corpus eval/corpus``
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Any

from app.core.settings import Settings
from app.ingestion.parsers.registry import parse_file
from app.tables.extract import TOTAL_COLUMN, detect_tables
from app.tables.store import connect_readonly, write_tables
from eval.generate_corpus.manifest import Manifest

FILES = {
    "staff": ("hr/staff_directory.xlsx", "موظفو المقر الرئيسي"),
    "budget": ("finance/budget_2026.xlsx", "تفصيل الإدارات"),
    "summary": ("finance/budget_2026.xlsx", "ملخص"),
    "p2025": ("projects/projects_register.xlsx", "2025"),
    "p2026": ("projects/projects_register.xlsx", "2026"),
    "vendors": ("finance/vendors.csv", "vendors"),
    "inventory": ("legacy/inventory_2025.xls", "Inventory 2025"),
    "fleet": ("ops/fleet_maintenance.tsv", "fleet_maintenance"),
}
NT = f"NOT {TOTAL_COLUMN}"
Q1P, Q1A = '"2026 / الربع الأول / مخطط"', '"2026 / الربع الأول / فعلي"'
PLANNED = " + ".join(
    f'"2026 / {q} / مخطط"' for q in ("الربع الأول", "الربع الثاني", "الربع الثالث", "الربع الرابع")
)
# computed key -> (SQL, formatter)
CHECKS: dict[str, tuple[str, str]] = {
    "staff.total": ("SELECT count(*) FROM t.staff", "int"),
    "staff.it_count": ("SELECT count(*) FROM t.staff WHERE \"الإدارة\" = 'تقنية المعلومات'", "int"),
    "staff.hr_count": ("SELECT count(*) FROM t.staff WHERE \"الإدارة\" = 'الموارد البشرية'", "int"),
    "staff.ops_jeddah": (
        "SELECT count(*) FROM t.staff WHERE \"الإدارة\" = 'العمليات' AND \"المدينة\" = 'جدة'",
        "int",
    ),
    "staff.grade_a": ("SELECT count(*) FROM t.staff WHERE \"المرتبة\" = 'A'", "int"),
    "staff.earliest_name": ('SELECT "الاسم" FROM t.staff ORDER BY "تاريخ التعيين" LIMIT 1', "str"),
    "staff.hired_2020_plus": (
        'SELECT count(*) FROM t.staff WHERE year("تاريخ التعيين") >= 2020',
        "int",
    ),
    "budget.it_planned_total": (
        f"SELECT {PLANNED} FROM t.budget WHERE \"الإدارة\" = 'تقنية المعلومات'",
        "thousands",
    ),
    "budget.hse_q2_actual": (
        'SELECT "2026 / الربع الثاني / فعلي" FROM t.budget WHERE '
        "\"الإدارة\" = 'الصحة والسلامة والبيئة'",
        "thousands",
    ),
    "budget.q1_actual_all": (f"SELECT sum({Q1A}) FROM t.budget WHERE {NT}", "thousands"),
    "budget.q1_max_overspend_dept_ar": (
        f'SELECT "الإدارة" FROM t.budget WHERE {NT} ORDER BY {Q1A} - {Q1P} DESC LIMIT 1',
        "str",
    ),
    "budget.planned_all": (f"SELECT sum({PLANNED}) FROM t.budget WHERE {NT}", "thousands"),
    "proj.2025_completed": ("SELECT count(*) FROM t.p2025 WHERE \"Status\" = 'Completed'", "int"),
    "proj.2026_inprogress_budget": (
        'SELECT sum("Budget (SAR)") FROM t.p2026 WHERE "Status" = \'In Progress\'',
        "thousands",
    ),
    "proj.2026_largest_code": (
        'SELECT "Project Code" FROM t.p2026 ORDER BY "Budget (SAR)" DESC LIMIT 1',
        "str",
    ),
    "vendors.riyadh_count": ("SELECT count(*) FROM t.vendors WHERE \"المدينة\" = 'الرياض'", "int"),
    "vendors.tech_total": (
        'SELECT sum("قيمة العقد (ريال)") FROM t.vendors WHERE "الفئة" = \'تقنية\'',
        "thousands",
    ),
    "vendors.top_name": (
        'SELECT "اسم المورد" FROM t.vendors ORDER BY "التقييم" DESC LIMIT 1',
        "str",
    ),
    "inv.safety_qty": (
        'SELECT sum("Quantity") FROM t.inventory WHERE "Category" = \'Safety\'',
        "thousands",
    ),
    "fleet.max_km_plate": (
        'SELECT "Plate" FROM t.fleet ORDER BY "Odometer (km)" DESC LIMIT 1',
        "str",
    ),
    "fleet.jubail_count": ("SELECT count(*) FROM t.fleet WHERE \"Site\" = 'Jubail'", "int"),
}


def _fmt(value: Any, kind: str) -> str:
    if kind == "thousands":
        return f"{int(value):,}"
    return str(value)


def check(corpus: Path, settings: Settings | None = None) -> list[tuple[str, str, str, bool]]:
    """Return (key, expected, got, ok) for every check."""
    settings = settings or Settings()
    m = Manifest.load(corpus / "manifest.json")
    work = Path(tempfile.mkdtemp(prefix="tables-check-"))
    tables = []
    for alias, (path, sheet) in FILES.items():
        doc = parse_file(
            corpus / path,
            path.rsplit(".", 1)[1],
            settings,
            image_sink=lambda b, e: "k",
            original_key=path,
            work=work / alias,
        )
        unit = next(u for u in doc.units if u.sheet == sheet)
        found, _ = detect_tables(unit.blocks[0].rows, header_rows_hint=0)
        tables.append((alias, found[0]))
    write_tables(work / "t.duckdb", tables)
    con = connect_readonly([("t", work / "t.duckdb")])
    out = []
    for key, (sql, kind) in CHECKS.items():
        got_raw = con.execute(sql).fetchone()
        got = _fmt(got_raw[0], kind) if got_raw else "<none>"
        expected = m.computed[key]
        out.append((key, expected, got, got == expected))
    return out


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    args = ap.parse_args(argv)
    rows = check(args.corpus)
    for key, exp, got, ok in rows:
        print(f"{'OK  ' if ok else 'FAIL'} {key:34} expected={exp:28} sql={got}")
    print(f"{sum(r[3] for r in rows)}/{len(rows)} answers reproduced by SQL over DuckDB")
    return 0 if all(r[3] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
