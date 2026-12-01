"""The imaginary organisation and all seeded data used by the corpus.

Everything is fictional. Fixed narrative facts are constants here so that documents and
questions share one source of truth; tabular data is generated from the seed, and every
answer that requires a calculation is computed here (never typed by hand).
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

ORG_AR = "شركة رمال الشرق للحلول الهندسية"
ORG_EN = "Eastern Sands Engineering Solutions"
ORG_SHORT = "ESES"

# Roles used by the evaluation (document visibility). chat_user = general staff.
ROLE_GENERAL = "chat_user"
ROLE_HR = "hr"
ROLE_EXEC = "executive"
ALL_ROLES = [ROLE_GENERAL, ROLE_HR, ROLE_EXEC]
PUBLIC = list(ALL_ROLES)


@dataclass(frozen=True)
class Department:
    """A department of the organisation."""

    code: str
    ar: str
    en: str
    head_ar: str
    head_en: str
    floor: int
    extension: str


DEPARTMENTS: list[Department] = [
    Department(
        "HR",
        "الموارد البشرية",
        "Human Resources",
        "نورة عبدالله القحطاني",
        "Noura Al-Qahtani",
        2,
        "2210",
    ),
    Department("FIN", "المالية", "Finance", "فهد ناصر الدوسري", "Fahad Al-Dosari", 3, "2310"),
    Department(
        "IT",
        "تقنية المعلومات",
        "Information Technology",
        "ريم أحمد الشهري",
        "Reem Al-Shehri",
        4,
        "2410",
    ),
    Department(
        "PRC",
        "المشتريات",
        "Procurement",
        "عبدالرحمن صالح الغامدي",
        "Abdulrahman Al-Ghamdi",
        3,
        "2350",
    ),
    Department("OPS", "العمليات", "Operations", "ماجد علي الزهراني", "Majed Al-Zahrani", 1, "2110"),
    Department(
        "HSE",
        "الصحة والسلامة والبيئة",
        "Health, Safety and Environment",
        "سلمان يوسف المطيري",
        "Salman Al-Mutairi",
        1,
        "2150",
    ),
    Department(
        "PMO",
        "مكتب إدارة المشاريع",
        "Project Management Office",
        "ليلى حسن العتيبي",
        "Layla Al-Otaibi",
        5,
        "2510",
    ),
]
DEPT = {d.code: d for d in DEPARTMENTS}

CEO_AR = "م. خالد سعيد العمري"
CEO_EN = "Eng. Khalid Al-Omari"
COO_AR = "طارق محمد الحربي"
COO_EN = "Tariq Al-Harbi"

# ---------------------------------------------------------------------------
# Fact registry: every fact a question can ask about. id -> description.
# Builders may only place facts registered here.
# ---------------------------------------------------------------------------
FACTS: dict[str, str] = {
    # HR - leave policy (two versions)
    "leave.annual.v1": "Annual leave 21 days (leave policy v1, superseded)",
    "leave.annual.v2": "Annual leave 30 days (leave policy v2, latest)",
    "leave.carryover.v1": "Carry-over max 10 days (v1, superseded)",
    "leave.carryover.v2": "Carry-over max 15 days (v2, latest)",
    "leave.sick": "Sick leave: first 30 days full pay, next 60 days 75% pay (both versions)",
    "leave.maternity": "Maternity leave 10 weeks full pay (both versions)",
    "leave.remote.v2": "Remote work up to 2 days per week (only in v2)",
    "leave.marriage": "Marriage leave 5 days full pay (table, both versions)",
    "leave.bereavement": "Bereavement leave 3 days full pay (table, both versions)",
    "leave.request_notice": "Annual leave request at least 14 days in advance (footnote, both)",
    "leave.effective.v2": "Leave policy v2 effective 2026-01-01",
    # IT security policy (EN, tracked changes)
    "itsec.password_length": "Minimum password length 12 characters (tracked change from 8)",
    "itsec.password_expiry": "Passwords expire every 90 days",
    "itsec.lockout": "Account locked after 5 failed attempts",
    "itsec.mfa": "MFA mandatory for remote access and email",
    "itsec.incident_hours": "Security incidents reported within 24 hours to the Security Desk",
    "itsec.encryption": "Laptops must use full-disk encryption (footnote: BitLocker)",
    "itsec.owner": "Policy owner: IT department, reviewed annually",
    # Procurement (AR, no heading styles, text box)
    "prc.direct_limit": "Direct purchase up to 50,000 SAR",
    "prc.quotes_band": "50,001-500,000 SAR requires three quotations",
    "prc.tender": "Above 500,000 SAR requires a public tender",
    "prc.committee": "Procurement committee of 5 members",
    "prc.form": "Form PRC-07 must be attached to every request (text box only)",
    "prc.payment_terms": "Supplier payment within 45 days of invoice",
    # Minutes (AR, no structure)
    "min.date": "Management meeting held 2026-03-15",
    "min.attendees": "9 attendees",
    "min.jeddah": "Decision: open Jeddah branch in Q3 2026",
    "min.training_budget": "Decision: allocate 1.2 million SAR for training",
    "min.next": "Next meeting 2026-04-12",
    # Bilingual memo
    "memo.relocation": "IT department moves to Building C, floor 4, effective 2026-05-01",
    "memo.parking": "Temporary parking in lot P3 during the move",
    # Travel policy (EN)
    "travel.perdiem_a": "Per diem grade A 1,200 SAR/day",
    "travel.perdiem_b": "Per diem grade B 800 SAR/day",
    "travel.perdiem_c": "Per diem grade C 500 SAR/day",
    "travel.business_class": "Business class only for grade A on flights over 6 hours",
    "travel.claims": "Expense claims within 30 days of return",
    # Training programme (AR, fact only inside an embedded image)
    "train.hours": "40 mandatory training hours per employee per year (image only)",
    "train.platform": "Training platform name: منصة نماء (Namaa)",
    # Legacy files
    "archive.financial": "Financial records retained 10 years (.doc)",
    "archive.hr": "HR records retained 5 years after end of service (.doc)",
    "rtf.ramadan_hours": "Ramadan working hours 10:00-15:00 (.rtf)",
    "odt.vehicle_replace": "Company vehicles replaced every 5 years or 200,000 km (.odt)",
    "ppt.q1_revenue": "Q1 2026 revenue 48.6 million SAR (.ppt)",
    "ppt.csat": "Customer satisfaction 87% (.ppt)",
    # Strategy deck (AR)
    "strat.vision": "Vision: leading engineering partner in the region by 2030",
    "strat.revenue_target": "2026 revenue target 210 million SAR (table slide)",
    "strat.hiring": "Plan to hire 120 engineers in 2026 (speaker notes only)",
    "strat.energy": "Reduce energy consumption by 15% (image-only slide)",
    "strat.revenue_history": "Revenue chart: 2023 150, 2024 168, 2025 185 (million SAR)",
    "strat.incident_target": "2026 target: fewer than 10 recordable incidents (table slide)",
    "strat.values": "Values: integrity, excellence, safety first (free text box)",
    # IT roadmap deck (EN)
    "itr.falcon": "ERP 'Project Falcon' go-live 2026-09-01",
    "itr.uptime": "Data centre Tier III, uptime target 99.95% (image-only slide)",
    "itr.vendor": "ERP integration partner: Bluepeak Systems",
    "itr.cloud_note": "Email migration to on-prem Exchange cluster in Q4 (speaker notes)",
    # Projects status deck (AR/EN)
    "pst.p101": "Project P-101 desalination plant upgrade 65% complete",
    "pst.p104": "Project P-104 delayed due to equipment supply",
    "pst.p104_progress": "Project P-104 progress 30%, status delayed (table)",
    # Tables (whole-table facts; values are computed)
    "tbl.budget": "Budget 2026: per-department quarterly planned/actual (detail sheet)",
    "tbl.budget_summary": "Budget 2026: yearly planned/actual totals per department (summary)",
    "tbl.staff": "HQ staff directory workbook (80 HQ staff, not the whole company)",
    "tbl.projects_2025": "PMO register of major projects, 2025 sheet (subset of all projects)",
    "tbl.projects_2026": "PMO register of major projects, 2026 sheet (subset of all projects)",
    "tbl.vendors": "Vendors CSV",
    "tbl.inventory": "Inventory 2025 (.xls)",
    "tbl.fleet": "Fleet maintenance TSV",
    "tbl.salary": "Salary scale (restricted)",
    "tbl.departments_json": "Departments JSON array",
    # PDFs
    "ar25.revenue": "2025 revenue 185 million SAR (annual report p.2)",
    "ar25.employees": "1,140 employees at end of 2025 (annual report p.3, table)",
    "ar25.projects_done": "37 projects completed in 2025 (annual report p.3)",
    "ar25.ceo_message": "CEO message: focus on localisation and digital transformation (p.4)",
    "brief.energy_cut": "Jubail pilot plant cut energy use 18% (two-column brief p.1)",
    "brief.cost": "Pilot cost 4.2 million SAR (two-column brief p.2)",
    "safety.incidents": "14 recordable incidents in 2025 (scanned report p.1)",
    "safety.lti": "3 lost-time injuries in 2025 (scanned report p.2)",
    "safety.manhours": "2.4 million man-hours worked (scanned report p.2)",
    "contract.number": "Contract C-2026-118 with Al-Mada Contracting (mixed PDF, text)",
    "contract.value": "Contract value 3,750,000 SAR (mixed PDF, text)",
    "contract.duration": "Contract duration 24 months (mixed PDF, image only)",
    "board.dividend": "Board resolution: dividend 2 SAR/share (password-protected PDF)",
    "audit.findings": "Internal audit: 6 findings, 2 high-risk (EN PDF p.1)",
    "audit.auditor": "External auditor Northgate & Partners (EN PDF p.1)",
    "audit.deadline": "Remediation deadline 2026-06-30 (EN PDF p.2)",
    "legacy_pdf.summer_hours": "Summer hours circular: 7 am to 2 pm (presentation-form PDF)",
    "restr.merge": "Restructuring: merge OPS and HSE into one sector in 2027 (restricted)",
    "restr.layers": "Restructuring: management layers reduced from 6 to 4 (restricted)",
    # Deliberate contradictions between documents (conflicting_sources category)
    "conf.headcount_newsletter": "HR newsletter: 1,152 employees end-2025 (vs annual report 1,140)",
    "conf.jeddah_opening_announcement": "Announcement: Jeddah branch opens October 2026 "
    "(vs minutes: Q3 2026)",
    "conf.training_budget_program": "Training programme: 2026 budget 1.5 million SAR "
    "(vs minutes: 1.2 million)",
    "conf.q1_revenue_flash": "Finance flash: Q1 2026 revenue 46.8 million SAR "
    "(vs quarterly review: 48.6 million)",
    "conf.mail_retention_policy": "IT security policy: email retained 2 years "
    "(vs mail config: 365 days)",
    # Images
    "img.email_maintenance": "Email maintenance Friday 2026-02-20, 1-5 am (notice scan)",
    "img.org_hse": "Org chart: HSE and OPS report to COO Tariq Al-Harbi (diagram)",
    "img.receipt_total": "Receipt total 4,370.50 SAR, receipt no. 88123 (scan)",
    "img.sprint": "Whiteboard: Sprint 14 goal API auth, deadline 2026-06-18",
    "img.chart_q3": "Bar chart: Q3 2025 incidents = 4",
    # Text files
    "txt.helpdesk": "IT helpdesk extension 2020 (FAQ txt)",
    "txt.hours": "Working hours Sun-Thu 7:30-15:30 (FAQ txt)",
    "txt.parking_visitors": "Building B parking reserved for visitors (cp1256 circular)",
    "txt.assembly": "Emergency assembly point: north parking lot (UTF-16 notes)",
    "txt.no_smoking": "Smoking fine 500 SAR (ISO-8859-6 notice)",
    "md.probation": "Probation period 90 days (onboarding md)",
    "md.badge": "Staff ID badge from Security Office, Building A ground floor (onboarding md)",
    "log.backup_fail": "Nightly backup failed 2026-02-03 02:15: disk quota exceeded (log)",
    "xml.mail_retention": "Mail retention 365 days (config XML)",
    "html.award": "Won Engineering Excellence Award 2025 (intranet HTML)",
    "yaml.offsite": "Next offsite: AlUla, November 2026 (YAML, unknown format)",
}


# ---------------------------------------------------------------------------
# Seeded tabular data
# ---------------------------------------------------------------------------
FIRST_NAMES = [
    "محمد",
    "أحمد",
    "عبدالله",
    "فيصل",
    "سارة",
    "نوف",
    "هند",
    "عمر",
    "يوسف",
    "منى",
    "لمى",
    "سلطان",
    "تركي",
    "ريم",
    "دانة",
    "بدر",
    "نايف",
    "أمل",
    "خالد",
    "جواهر",
    "مشاعل",
    "زياد",
]
FAMILY_NAMES = [
    "العنزي",
    "الشمري",
    "الحربي",
    "القحطاني",
    "الدوسري",
    "الغامدي",
    "الزهراني",
    "العتيبي",
    "المالكي",
    "السبيعي",
    "البقمي",
    "الرشيدي",
    "الشهري",
    "العسيري",
    "الجهني",
    "السلمي",
]
CITIES = ["الرياض", "جدة", "الدمام"]
GRADES = ["A", "B", "C", "D"]


@dataclass(frozen=True)
class Employee:
    """Row of the staff directory."""

    emp_id: str
    name: str
    dept: str
    grade: str
    city: str
    hire_date: date


@dataclass(frozen=True)
class BudgetLine:
    """Department budget: planned/actual per quarter, thousands of SAR."""

    dept: str
    planned: tuple[int, int, int, int]
    actual: tuple[int, int, int, int]


@dataclass(frozen=True)
class Project:
    """Row of the projects register."""

    code: str
    name: str
    manager: str
    dept: str
    start: date
    end: date
    budget: int
    status: str


@dataclass(frozen=True)
class Vendor:
    """Row of the vendors CSV."""

    name: str
    city: str
    category: str
    rating: float
    contract_value: int


@dataclass(frozen=True)
class InventoryItem:
    """Row of the inventory sheet."""

    code: str
    name: str
    category: str
    qty: int
    unit_price: float


@dataclass(frozen=True)
class Vehicle:
    """Row of the fleet TSV."""

    plate: str
    model: str
    year: int
    odometer_km: int
    last_service: date
    site: str


@dataclass
class OrgData:
    """All seeded tables plus computed answers."""

    employees: list[Employee]
    budget: list[BudgetLine]
    projects_2025: list[Project]
    projects_2026: list[Project]
    vendors: list[Vendor]
    inventory: list[InventoryItem]
    fleet: list[Vehicle]
    salary_scale: dict[str, tuple[int, int]]
    computed: dict[str, str]


def _fmt_int(n: int) -> str:
    return f"{n:,}"


class AmbiguousDataError(ValueError):
    """Generated data would make a computed answer ambiguous (e.g. a tied maximum)."""


def build_org_data(seed: int, max_attempts: int = 50) -> OrgData:
    """Generate all tables deterministically from ``seed`` and compute answer values.

    If a draw makes any computed answer ambiguous, the next sub-seed is tried; the result
    is still a pure function of ``seed``.
    """
    for attempt in range(max_attempts):
        try:
            return _build_once(random.Random(f"{seed}:{attempt}"))
        except AmbiguousDataError:
            continue
    raise AmbiguousDataError(f"no unambiguous dataset after {max_attempts} attempts")


def _build_once(rng: random.Random) -> OrgData:

    dept_weights = {"HR": 8, "FIN": 9, "IT": 14, "PRC": 7, "OPS": 22, "HSE": 10, "PMO": 10}
    employees: list[Employee] = []
    used: set[str] = set()
    n = 0
    for code, count in dept_weights.items():
        for _ in range(count):
            while True:
                name = f"{rng.choice(FIRST_NAMES)} {rng.choice(FAMILY_NAMES)}"
                if name not in used:
                    used.add(name)
                    break
            n += 1
            employees.append(
                Employee(
                    emp_id=f"E-{1000 + n}",
                    name=name,
                    dept=code,
                    grade=rng.choices(GRADES, weights=[1, 3, 5, 4])[0],
                    city=rng.choices(CITIES, weights=[5, 3, 4])[0],
                    hire_date=date(2010, 1, 1) + timedelta(days=rng.randint(0, 5800)),
                )
            )
    rng.shuffle(employees)

    budget: list[BudgetLine] = []
    for d in DEPARTMENTS:
        base = rng.randint(4, 30) * 100
        planned = tuple(base + rng.randint(-3, 3) * 50 for _ in range(4))
        actual = tuple(p + rng.randint(-6, 6) * 25 for p in planned)
        budget.append(BudgetLine(d.code, planned, actual))  # type: ignore[arg-type]

    statuses = ["Completed", "In Progress", "On Hold", "Planned"]
    pnames = [
        "Desalination plant upgrade",
        "SCADA modernisation",
        "Pipeline inspection drones",
        "Warehouse automation",
        "Solar carport",
        "Substation retrofit",
        "HSE training portal",
        "Road network survey",
        "Water network GIS",
        "Cooling tower refurbishment",
        "Fleet telematics",
        "Digital twin pilot",
        "Data centre expansion",
        "Smart metering",
    ]
    managers = [e.name for e in employees if e.grade in ("A", "B")]

    def projects(year: int, count: int, status_weights: list[int]) -> list[Project]:
        out = []
        names = rng.sample(pnames, count)
        for i in range(count):
            start = date(year, rng.randint(1, 9), rng.randint(1, 28))
            out.append(
                Project(
                    code=f"P-{year}-{i + 1:02d}",
                    name=names[i],
                    manager=rng.choice(managers),
                    dept=rng.choice(["OPS", "IT", "HSE", "PMO"]),
                    start=start,
                    end=start + timedelta(days=rng.randint(120, 600)),
                    budget=rng.randint(8, 120) * 25_000,
                    status=rng.choices(statuses, weights=status_weights)[0],
                )
            )
        return out

    p2025 = projects(2025, 10, [6, 2, 1, 0])
    p2026 = projects(2026, 12, [1, 6, 2, 3])

    vendor_names = [
        "مؤسسة الأفق للتوريدات",
        "شركة النخبة للتقنية",
        "مصنع الخليج للأنابيب",
        "شركة المدى للمقاولات",
        "مؤسسة الريادة للخدمات",
        "شركة البيان للأنظمة",
        "مؤسسة السواحل للنقل",
        "شركة الإتقان الصناعية",
        "مكتب الرؤية للاستشارات",
        "شركة الواحة للمعدات",
        "مؤسسة الصفوة للصيانة",
        "شركة الجزيرة للكابلات",
        "شركة ميزان للحلول المالية",
        "مؤسسة الدرع للأمن",
        "شركة الشروق للطاقة",
        "شركة النبراس للتدريب",
        "مؤسسة قمم للتجهيزات",
        "شركة المسار اللوجستية",
    ]
    vcats = ["تقنية", "مقاولات", "معدات", "خدمات", "استشارات"]
    vendors = [
        Vendor(
            name=v,
            city=rng.choice(CITIES),
            category=rng.choice(vcats),
            rating=round(rng.uniform(2.5, 5.0), 1),
            contract_value=rng.randint(4, 300) * 5_000,
        )
        for v in vendor_names
    ]

    inv_cats = ["Safety", "Electrical", "Plumbing", "IT"]
    inv_items = [
        ("Safety helmet", "Safety"),
        ("Safety gloves", "Safety"),
        ("Reflective vest", "Safety"),
        ("Fire extinguisher 6kg", "Safety"),
        ("Copper cable 4mm", "Electrical"),
        ("Circuit breaker 32A", "Electrical"),
        ("LED floodlight", "Electrical"),
        ("PVC pipe 110mm", "Plumbing"),
        ("Gate valve 2in", "Plumbing"),
        ("Water pump 5HP", "Plumbing"),
        ("Laptop 14in", "IT"),
        ("Network switch 24p", "IT"),
        ("UPS 3kVA", "IT"),
        ("Monitor 27in", "IT"),
    ]
    assert {c for _, c in inv_items} == set(inv_cats)
    inventory = [
        InventoryItem(
            code=f"INV-{100 + i}",
            name=name,
            category=cat,
            qty=rng.randint(5, 400),
            unit_price=round(rng.uniform(15, 4500), 2),
        )
        for i, (name, cat) in enumerate(inv_items)
    ]

    models = ["Toyota Hilux", "Nissan Patrol", "Isuzu D-Max", "Ford Ranger", "Toyota Land Cruiser"]
    sites = ["Dammam", "Jubail", "Riyadh", "Jeddah"]
    fleet = []
    plates_seen: set[str] = set()
    while len(fleet) < 15:
        plate = (
            f"{rng.choice('ABDEHJKLNRSTUVXZ')}{rng.choice('ABDEHJKLNRSTUVXZ')}"
            f"{rng.choice('ABDEHJKLNRSTUVXZ')}-{rng.randint(1000, 9999)}"
        )
        if plate in plates_seen:
            continue
        plates_seen.add(plate)
        fleet.append(
            Vehicle(
                plate=plate,
                model=rng.choice(models),
                year=rng.randint(2017, 2025),
                odometer_km=rng.randint(15_000, 260_000),
                last_service=date(2025, 1, 1) + timedelta(days=rng.randint(0, 330)),
                site=rng.choice(sites),
            )
        )

    salary_scale = {
        "A": (32000, 48000),
        "B": (21000, 31500),
        "C": (13500, 20500),
        "D": (8000, 13000),
    }

    computed = _compute(employees, budget, p2025, p2026, vendors, inventory, fleet)
    return OrgData(
        employees, budget, p2025, p2026, vendors, inventory, fleet, salary_scale, computed
    )


def _unique_max[T](items: list[T], key: Callable[[T], float]) -> T:
    """Return the unique maximum; raise if tied (a tied answer would be ambiguous)."""
    best = max(items, key=key)
    if sum(1 for i in items if key(i) == key(best)) != 1:
        raise AmbiguousDataError("tied maximum")
    return best


def _compute(
    employees: list[Employee],
    budget: list[BudgetLine],
    p2025: list[Project],
    p2026: list[Project],
    vendors: list[Vendor],
    inventory: list[InventoryItem],
    fleet: list[Vehicle],
) -> dict[str, str]:
    c: dict[str, str] = {}
    c["staff.total"] = str(len(employees))
    c["staff.it_count"] = str(sum(e.dept == "IT" for e in employees))
    c["staff.hr_count"] = str(sum(e.dept == "HR" for e in employees))
    c["staff.ops_jeddah"] = str(sum(e.dept == "OPS" and e.city == "جدة" for e in employees))
    c["staff.jeddah_count"] = str(sum(e.city == "جدة" for e in employees))
    c["staff.grade_a"] = str(sum(e.grade == "A" for e in employees))
    c["staff.dammam"] = str(sum(e.city == "الدمام" for e in employees))
    earliest = min(employees, key=lambda e: e.hire_date)
    c["staff.earliest_name"] = earliest.name
    c["staff.earliest_date"] = earliest.hire_date.isoformat()
    c["staff.hired_2020_plus"] = str(sum(e.hire_date.year >= 2020 for e in employees))

    b = {x.dept: x for x in budget}
    c["budget.it_planned_total"] = _fmt_int(sum(b["IT"].planned))
    c["budget.hse_q2_actual"] = _fmt_int(b["HSE"].actual[1])
    c["budget.fin_q4_planned"] = _fmt_int(b["FIN"].planned[3])
    c["budget.q1_actual_all"] = _fmt_int(sum(x.actual[0] for x in budget))
    c["budget.planned_all"] = _fmt_int(sum(sum(x.planned) for x in budget))
    over = _unique_max(budget, key=lambda x: x.actual[0] - x.planned[0])
    c["budget.q1_max_overspend_dept_code"] = over.dept
    c["budget.q1_max_overspend_dept_ar"] = DEPT[over.dept].ar
    c["budget.q1_max_overspend_amount"] = _fmt_int(over.actual[0] - over.planned[0])
    c["budget.ops_actual_total"] = _fmt_int(sum(b["OPS"].actual))
    c["budget.ops_planned_total"] = _fmt_int(sum(b["OPS"].planned))

    c["proj.2025_completed"] = str(sum(p.status == "Completed" for p in p2025))
    c["proj.2026_inprogress_budget"] = _fmt_int(
        sum(p.budget for p in p2026 if p.status == "In Progress")
    )
    c["proj.2026_inprogress_count"] = str(sum(p.status == "In Progress" for p in p2026))
    big = _unique_max(p2026, key=lambda p: p.budget)
    c["proj.2026_largest_code"] = big.code
    c["proj.2026_largest_name"] = big.name
    c["proj.2026_largest_budget"] = _fmt_int(big.budget)
    c["proj.2026_07_manager"] = p2026[6].manager
    c["proj.2026_07_name"] = p2026[6].name

    c["vendors.riyadh_count"] = str(sum(v.city == "الرياض" for v in vendors))
    top = _unique_max(vendors, key=lambda v: v.rating)
    c["vendors.top_name"] = top.name
    c["vendors.top_rating"] = f"{top.rating:.1f}"
    c["vendors.tech_total"] = _fmt_int(
        sum(v.contract_value for v in vendors if v.category == "تقنية")
    )
    c["vendors.almada_city"] = next(v.city for v in vendors if v.name == "شركة المدى للمقاولات")

    c["inv.safety_qty"] = _fmt_int(sum(i.qty for i in inventory if i.category == "Safety"))
    c["inv.it_value"] = f"{sum(i.qty * i.unit_price for i in inventory if i.category == 'IT'):,.2f}"
    ups = next(i for i in inventory if i.name == "UPS 3kVA")
    c["inv.ups_qty"] = str(ups.qty)

    hi = _unique_max(fleet, key=lambda v: v.odometer_km)
    c["fleet.max_km_plate"] = hi.plate
    c["fleet.max_km"] = _fmt_int(hi.odometer_km)
    c["fleet.over_200k"] = str(sum(v.odometer_km > 200_000 for v in fleet))
    c["fleet.jubail_count"] = str(sum(v.site == "Jubail" for v in fleet))
    return c
