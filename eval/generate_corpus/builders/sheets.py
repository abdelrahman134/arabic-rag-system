"""Spreadsheets and delimited files: merged cells, multi-row headers, title rows, CSV/TSV."""

from __future__ import annotations

import csv
import io
import tempfile
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from eval.generate_corpus.context import Corpus
from eval.generate_corpus.facts import DEPT, PUBLIC, ROLE_EXEC, ROLE_HR, Project

BOLD = Font(bold=True)
HEAD_FILL = PatternFill("solid", fgColor="DCE6F1")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
QUARTERS_AR = ["الربع الأول", "الربع الثاني", "الربع الثالث", "الربع الرابع"]


def _wb() -> Workbook:
    wb = Workbook()
    p = wb.properties
    p.creator = p.lastModifiedBy = "ESES Finance"
    p.created = p.modified = datetime(2026, 1, 10, 8, 0, 0)
    return wb


def _head(ws: Worksheet, row: int, values: list[str]) -> None:
    for col, v in enumerate(values, start=1):
        cell = ws.cell(row=row, column=col, value=v)
        cell.font, cell.fill, cell.alignment = BOLD, HEAD_FILL, CENTER


def build_budget(c: Corpus) -> None:
    """Budget workbook: title row, 3-row merged header, RTL sheet, totals, notes sheet."""
    path = "finance/budget_2026.xlsx"
    e = c.add(
        path,
        title="الميزانية التشغيلية 2026",
        languages=["ar", "en"],
        features=[
            "merged_cells",
            "multi_row_header",
            "multiple_sheets",
            "title_row",
            "rtl_sheet",
            "totals_row",
        ],
        allowed_roles=PUBLIC,
    )
    wb = _wb()
    summary = wb.active
    summary.title = "ملخص"
    summary.sheet_view.rightToLeft = True
    summary["A1"] = "ملخص الميزانية التشغيلية 2026 (بآلاف الريالات)"
    summary["A1"].font = Font(bold=True, size=14)
    _head(summary, 3, ["الإدارة", "إجمالي المخطط", "إجمالي الفعلي"])
    for i, b in enumerate(c.data.budget, start=4):
        summary.cell(i, 1, DEPT[b.dept].ar)
        summary.cell(i, 2, sum(b.planned))
        summary.cell(i, 3, sum(b.actual))

    ws = wb.create_sheet("تفصيل الإدارات")
    ws.sheet_view.rightToLeft = True
    ws.merge_cells("A1:I1")
    ws["A1"] = "الميزانية التشغيلية 2026 حسب الإدارة (بآلاف الريالات)"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = CENTER
    ws.merge_cells("A2:A4")
    ws["A2"] = "الإدارة"
    ws.merge_cells("B2:I2")
    ws["B2"] = "2026"
    for q in range(4):
        col = 2 + q * 2
        ws.merge_cells(start_row=3, start_column=col, end_row=3, end_column=col + 1)
        ws.cell(3, col, QUARTERS_AR[q])
        ws.cell(4, col, "مخطط")
        ws.cell(4, col + 1, "فعلي")
    for row in ws.iter_rows(min_row=2, max_row=4):
        for cell in row:
            cell.font, cell.fill, cell.alignment = BOLD, HEAD_FILL, CENTER
    r = 5
    for b in c.data.budget:
        ws.cell(r, 1, DEPT[b.dept].ar)
        for q in range(4):
            ws.cell(r, 2 + q * 2, b.planned[q])
            ws.cell(r, 3 + q * 2, b.actual[q])
        r += 1
    ws.cell(r, 1, "الإجمالي").font = BOLD
    for q in range(4):
        ws.cell(r, 2 + q * 2, sum(b.planned[q] for b in c.data.budget)).font = BOLD
        ws.cell(r, 3 + q * 2, sum(b.actual[q] for b in c.data.budget)).font = BOLD
    ws.column_dimensions["A"].width = 28

    notes = wb.create_sheet("Notes")
    notes["A1"] = "All amounts are in thousands of Saudi riyals (SAR '000)."
    notes["A2"] = "Approved by the Finance Committee on 20 December 2025."
    wb.save(c.path(path))
    c.place(e, "tbl.budget", "الربع الأول", sheet="تفصيل الإدارات", part="table")
    c.place(e, "tbl.budget_summary", "إجمالي المخطط", sheet="ملخص", part="table")


def build_staff(c: Corpus) -> None:
    """Simple Arabic directory: one header row, dates as real date cells."""
    path = "hr/staff_directory.xlsx"
    e = c.add(
        path,
        title="دليل موظفي المقر الرئيسي",
        languages=["ar"],
        features=["single_table", "dates"],
        allowed_roles=PUBLIC,
    )
    wb = _wb()
    ws = wb.active
    ws.title = "موظفو المقر الرئيسي"
    ws.sheet_view.rightToLeft = True
    _head(ws, 1, ["الرقم الوظيفي", "الاسم", "الإدارة", "المرتبة", "المدينة", "تاريخ التعيين"])
    for i, emp in enumerate(c.data.employees, start=2):
        ws.cell(i, 1, emp.emp_id)
        ws.cell(i, 2, emp.name)
        ws.cell(i, 3, DEPT[emp.dept].ar)
        ws.cell(i, 4, emp.grade)
        ws.cell(i, 5, emp.city)
        ws.cell(i, 6, emp.hire_date).number_format = "yyyy-mm-dd"
    wb.save(c.path(path))
    c.place(e, "tbl.staff", "الرقم الوظيفي", sheet="موظفو المقر الرئيسي", part="table")


def _project_sheet(ws: Worksheet, year: int, projects: list[Project]) -> None:
    ws["A1"] = f"ESES Projects Register {year}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Exported from the PMO system. Budgets in SAR."
    _head(
        ws,
        4,
        [
            "Project Code",
            "Project Name",
            "Manager",
            "Department",
            "Start Date",
            "End Date",
            "Budget (SAR)",
            "Status",
        ],
    )
    for i, p in enumerate(projects, start=5):
        ws.cell(i, 1, p.code)
        ws.cell(i, 2, p.name)
        ws.cell(i, 3, p.manager)
        ws.cell(i, 4, p.dept)
        ws.cell(i, 5, p.start).number_format = "dd/mm/yyyy"
        ws.cell(i, 6, p.end).number_format = "dd/mm/yyyy"
        ws.cell(i, 7, p.budget).number_format = "#,##0"
        ws.cell(i, 8, p.status)


def build_projects(c: Corpus) -> None:
    """English register: title rows above the header (header on row 4), one sheet per year."""
    path = "projects/projects_register.xlsx"
    e = c.add(
        path,
        title="Projects Register",
        languages=["en", "ar"],
        features=["title_rows_above_header", "multiple_sheets", "dates"],
        allowed_roles=PUBLIC,
    )
    wb = _wb()
    ws = wb.active
    ws.title = "2025"
    _project_sheet(ws, 2025, c.data.projects_2025)
    _project_sheet(wb.create_sheet("2026"), 2026, c.data.projects_2026)
    wb.save(c.path(path))
    c.place(e, "tbl.projects_2025", "Project Code", sheet="2025", part="table")
    c.place(e, "tbl.projects_2026", "Project Code", sheet="2026", part="table")


def build_salary(c: Corpus) -> None:
    """Restricted workbook (HR + executives only) - permission tests."""
    path = "hr/salary_scale_confidential.xlsx"
    e = c.add(
        path,
        title="سلم الرواتب - سري",
        languages=["ar"],
        features=["restricted"],
        allowed_roles=[ROLE_HR, ROLE_EXEC],
    )
    wb = _wb()
    ws = wb.active
    ws.title = "سلم الرواتب"
    ws.sheet_view.rightToLeft = True
    _head(ws, 1, ["المرتبة", "الحد الأدنى للراتب (ريال)", "الحد الأعلى للراتب (ريال)"])
    for i, (grade, (lo, hi)) in enumerate(c.data.salary_scale.items(), start=2):
        ws.cell(i, 1, grade)
        ws.cell(i, 2, lo).number_format = "#,##0"
        ws.cell(i, 3, hi).number_format = "#,##0"
    wb.save(c.path(path))
    for grade, (lo, hi) in c.data.salary_scale.items():
        c.manifest.computed[f"salary.{grade.lower()}_min"] = f"{lo:,}"
        c.manifest.computed[f"salary.{grade.lower()}_max"] = f"{hi:,}"
    c.place(e, "tbl.salary", "الحد الأعلى للراتب", sheet="سلم الرواتب", part="table")


def build_delimited(c: Corpus) -> None:
    """vendors.csv (UTF-8 with BOM, Arabic headers) and fleet TSV (English)."""
    path = "finance/vendors.csv"
    e = c.add(
        path,
        title="قائمة الموردين المعتمدين",
        languages=["ar"],
        features=["csv", "bom"],
        allowed_roles=PUBLIC,
        encoding="utf-8-sig",
    )
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["اسم المورد", "المدينة", "الفئة", "التقييم", "قيمة العقد (ريال)"])
    for v in c.data.vendors:
        w.writerow([v.name, v.city, v.category, f"{v.rating:.1f}", v.contract_value])
    c.path(path).write_text(buf.getvalue(), encoding="utf-8-sig", newline="")
    c.place(e, "tbl.vendors", "اسم المورد", sheet="vendors", part="table")

    path = "ops/fleet_maintenance.tsv"
    e = c.add(
        path,
        title="Fleet maintenance register",
        languages=["en"],
        features=["tsv"],
        allowed_roles=PUBLIC,
        encoding="utf-8",
    )
    buf = io.StringIO()
    w = csv.writer(buf, delimiter="\t", lineterminator="\n")
    w.writerow(["Plate", "Model", "Year", "Odometer (km)", "Last service", "Site"])
    for v in c.data.fleet:
        w.writerow([v.plate, v.model, v.year, v.odometer_km, v.last_service.isoformat(), v.site])
    c.path(path).write_text(buf.getvalue(), encoding="utf-8", newline="")
    c.place(e, "tbl.fleet", "Odometer (km)", sheet="fleet_maintenance", part="table")


def legacy_sources(c: Corpus, tmp: Path) -> dict[str, Path]:
    """Source .xlsx for the legacy .xls (converted later)."""
    wb = _wb()
    ws = wb.active
    ws.title = "Inventory 2025"
    _head(ws, 1, ["Item Code", "Item", "Category", "Quantity", "Unit Price (SAR)"])
    for i, it in enumerate(c.data.inventory, start=2):
        ws.cell(i, 1, it.code)
        ws.cell(i, 2, it.name)
        ws.cell(i, 3, it.category)
        ws.cell(i, 4, it.qty)
        ws.cell(i, 5, it.unit_price).number_format = "#,##0.00"
    src = tmp / "inventory_2025.xlsx"
    wb.save(src)
    e = c.add(
        "legacy/inventory_2025.xls",
        title="Inventory 2025",
        languages=["en"],
        features=["legacy_format"],
        allowed_roles=PUBLIC,
        source_of=src.name,
    )
    c.place(e, "tbl.inventory", "Unit Price (SAR)", sheet="Inventory 2025", part="table")
    return {"legacy/inventory_2025.xls": src}


def build_all(c: Corpus) -> dict[str, Path]:
    """Build every spreadsheet; return legacy sources still to be converted."""
    build_budget(c)
    build_staff(c)
    build_projects(c)
    build_salary(c)
    build_delimited(c)
    return legacy_sources(c, Path(tempfile.mkdtemp(prefix="legacy-xls-")))
