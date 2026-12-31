"""Turn raw grids (sheets, CSV, tables inside documents) into typed tables (CLAUDE.md §5.1 7).

Layout-agnostic header detection:
  * leading *title rows* (one distinct value, e.g. an expanded merged title) become the
    caption - they often carry units such as "بآلاف الريالات";
  * *header rows* = consecutive text-like rows before the first row with numeric/date data
    (max 4); multi-row headers are joined per column ("2026 / الربع الأول / مخطط");
  * an empty row ends a table (a sheet may hold several tables);
  * rows whose first cells say "الإجمالي/المجموع/Total" are flagged ``is_total_row`` so
    text-to-SQL can exclude them from aggregates.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$|^(\d{1,2})/(\d{1,2})/(\d{4})$")
_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?:[/-](\d{2,4}))?(?!\d)")
_CURRENCY = re.compile(r"(?i)\b(EGP|USD|SDR|SAR|AED|EUR|GBP|JPY|million|billion|mn|bn)\b")
_TOTAL = re.compile(
    r"^(الإجمالي|الاجمالي|المجموع|إجمالي|اجمالي|المجموع الكلي|total|grand total|sum)\b",
    re.IGNORECASE,
)
MAX_HEADER_ROWS = 4
TOTAL_COLUMN = "is_total_row"
MIN_RULE_ROWS, MAX_RULE_COLUMNS = 4, 8
#: A table scoring below this is not safe for text-to-SQL or aggregation.
STRUCTURE_MIN = 0.6
_FLAG_WEIGHTS = {
    "merged_year_header": 0.35,
    "year_columns_out_of_order": 0.25,
    "years_out_of_order": 0.2,
    "placeholder_headers": 0.15,
    "fused_header_value": 0.3,
    "row_cells_merged": 0.3,
}


@dataclass
class TypedTable:
    """A detected table."""

    columns: list[str]
    types: list[str]  # BIGINT | DOUBLE | DATE | VARCHAR
    rows: list[list[Any]]
    header_rows: list[list[str]]
    caption: list[str] = field(default_factory=list)
    first_data_row: int = 0  # index in the source grid
    total_rows: int = 0
    structure_score: float = 1.0
    structure_flags: list[str] = field(default_factory=list)
    #: position in the source row of each column (empty source columns are left out)
    cells: list[int] = field(default_factory=list)


def _norm(cell: str) -> str:
    return cell.strip().translate(_AR_DIGITS)


def parse_number(cell: str) -> float | int | None:
    """'1,200' -> 1200, '12.5%' -> 12.5, '(42)' -> -42, 'EGP 1 234' -> 1234.

    Arabic-Indic digits, Arabic decimal/thousands separators, currency
    prefixes/suffixes, percent signs and accounting negatives are accepted;
    anything that is not a single number returns None.
    """
    c = _norm(cell).strip()
    if not c:
        return None
    neg = (c.startswith("(") and c.endswith(")")) or c.endswith("-")
    c = c.strip("()[]").strip().replace("−", "-").replace("–", "-")
    c = c.replace("٪", "%").rstrip("%").strip()
    c = _CURRENCY.sub("", c)
    c = re.sub(r"[$€£¥]", "", c).replace("٫", ".").strip()
    if re.match(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$", c):
        c = c.replace(",", "")
    elif re.match(r"^[+-]?\d+,\d+$", c):  # decimal comma
        c = c.replace(",", ".")
    c = c.replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    if not re.match(r"^[+-]?\d+(\.\d+)?$", c):
        return None
    v = float(c)
    if neg:
        v = -v
    return int(v) if v.is_integer() and "." not in c else v


def cell_kind(cell: str) -> str:
    """'empty' | 'number' | 'date' | 'text'."""
    c = _norm(cell)
    if not c:
        return "empty"
    if parse_number(c) is not None:
        return "number"
    if _DATE.match(c):
        return "date"
    return "text"


def parse_date(cell: str) -> date | None:
    """ISO 'YYYY-MM-DD' or 'DD/MM/YYYY'."""
    m = _DATE.match(_norm(cell))
    if not m:
        return None
    if m.group(1):
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return date(int(m.group(6)), int(m.group(5)), int(m.group(4)))


def _repeat_ratio(row: list[str]) -> float:
    """Share of filled cells equal to their left neighbour (merged-cell header spans)."""
    pairs = [(a.strip(), b.strip()) for a, b in itertools.pairwise(row) if b.strip()]
    return sum(a == b for a, b in pairs) / len(pairs) if pairs else 0.0


def _is_data_row(row: list[str]) -> bool:
    kinds = [cell_kind(c) for c in row]
    filled = [k for k in kinds if k != "empty"]
    if not filled or _repeat_ratio(row) >= 0.5:  # horizontally repeated values = header span
        return False
    return sum(k in ("number", "date") for k in filled) / len(filled) >= 0.3


def _has_data(seg: list[list[str]]) -> bool:
    return any(_is_data_row(r) for r in seg) or any(
        cell_kind(c) in ("number", "date") for r in seg[1:] for c in r
    )


def _body_profile(seg: list[list[str]]) -> list[str]:
    """Majority cell kind per column over the lower half of the segment (the body)."""
    body = seg[len(seg) // 2 :] or seg
    width = max(len(r) for r in seg)
    profile = []
    for j in range(width):
        kinds = [cell_kind(r[j]) for r in body if j < len(r) and cell_kind(r[j]) != "empty"]
        profile.append(max(set(kinds), key=kinds.count) if kinds else "empty")
    return profile


def _is_header_like(row: list[str], profile: list[str]) -> bool:
    """Text where the body has numbers/dates, or merged-span repetition."""
    if _repeat_ratio(row) >= 0.5:
        return True
    typed_cols = [j for j, k in enumerate(profile) if k in ("number", "date")]
    if not typed_cols:
        return False
    return any(cell_kind(row[j]) == "text" for j in typed_cols if j < len(row))


def _is_title_row(row: list[str]) -> bool:
    values = {c.strip() for c in row if c.strip()}
    return len(values) == 1 and cell_kind(next(iter(values))) == "text"


def _segments(grid: list[list[str]]) -> list[tuple[int, list[list[str]]]]:
    segs: list[tuple[int, list[list[str]]]] = []
    cur: list[list[str]] = []
    start = 0
    for i, row in enumerate(grid):
        if any(c.strip() for c in row):
            if not cur:
                start = i
            cur.append(row)
        elif cur:
            segs.append((start, cur))
            cur = []
    if cur:
        segs.append((start, cur))
    return segs


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for i, n in enumerate(names):
        n = " ".join(n.split())[:120] or f"column_{i + 1}"
        if n in seen:
            seen[n] += 1
            n = f"{n} ({seen[n]})"
        else:
            seen[n] = 1
        out.append(n)
    return out


def _years(name: str) -> list[int]:
    return [int(m.group(1)) for m in _YEAR.finditer(name or "")]


def _merged_number_cell(name: str) -> bool:
    """Two numbers in one header cell: '2020/21 2021/22', '13,784 0.07%'."""
    return bool(re.search(r"\d[\d,./%]*\s+\d", name or ""))


def structure_flags(names: list[str], body: list[list[str]]) -> list[str]:
    """Structural defects of a detected table, from its header names and body.

    Text-presence checks cannot see these: Docling happily returns a table whose
    header merged two years into one column, whose years are out of order, or
    whose rows were collapsed into a single cell. Each flag lowers the score.
    """
    flags: list[str] = []
    year_lists = [(i, _years(n)) for i, n in enumerate(names) if _years(n)]
    if any(len(set(ys)) >= 2 for _, ys in year_lists):
        flags.append("merged_year_header")
    if any(ys != sorted(ys) for _, ys in year_lists if len(ys) >= 2):
        flags.append("years_out_of_order")
    seq = [ys[-1] for _, ys in year_lists]
    if len(seq) >= 2 and seq != sorted(seq):
        flags.append("year_columns_out_of_order")
    if sum(1 for n in names if re.match(r"^column_\d+$", n)) >= max(2, len(names) // 3):
        flags.append("placeholder_headers")
    if any(_merged_number_cell(n) for n in names) or any(
        len(n) > 40 and re.search(r"\d", n) for n in names
    ):
        flags.append("fused_header_value")
    merged_rows = 0
    month_or_year = re.compile(
        r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\b(19|20)\d{2}\b"
    )
    for r in body:
        for cell in r:
            c = _norm(cell)
            if (
                month_or_year.search(c)
                and len(re.findall(r"\d+(?:[.,]\d+)?", c)) >= 3
                and len(c.split()) >= 4
            ):
                merged_rows += 1
                break
    if merged_rows >= 2:
        flags.append("row_cells_merged")
    return flags


def total_mismatches(t: TypedTable) -> dict[str, list[str]]:
    """Columns of a scanned table whose stated total is not the sum of the rows above it.

    Columns with a % sign are averages or shares, not sums, and are left alone.
    """
    if TOTAL_COLUMN not in t.columns or not t.rows:
        return {}
    mark = t.columns.index(TOTAL_COLUMN)
    totals = [i for i, r in enumerate(t.rows) if r[mark]]
    if len(totals) != 1 or totals[0] < 2:  # one total under at least two rows
        return {}
    out: dict[str, list[str]] = {}
    for c, (name, kind) in enumerate(zip(t.columns, t.types, strict=True)):
        if c == mark or kind not in ("BIGINT", "DOUBLE") or "%" in name:
            continue
        above, stated = [r[c] for r in t.rows[: totals[0]]], t.rows[totals[0]][c]
        if stated is None or any(v is None for v in above):
            continue
        if abs(sum(above) - stated) > max(0.011 * len(above), 1e-6 * abs(stated)):
            out[name] = [f"{v:,}" for v in (*above, stated)]
    return out


def row_rules(t: TypedTable) -> tuple[list[str], set[tuple[int, int]], set[tuple[int, int]]]:
    """Arithmetic that holds across the columns of a scanned table: quantity x price = amount,
    or parts that add up to a total.

    Returns (the rules, cells of rows that fit, cells of rows that do not). A rule counts when
    at least four rows, and three of four rows, follow it. Nothing is corrected: a row that
    does not fit has a misread number, or a wrong number on the paper.
    """
    cols = [
        c for c, kind in enumerate(t.types)
        if kind in ("BIGINT", "DOUBLE") and "%" not in t.columns[c]
    ][:MAX_RULE_COLUMNS]  # fmt: skip
    mark = t.columns.index(TOTAL_COLUMN) if TOTAL_COLUMN in t.columns else None
    rows = [
        i for i, r in enumerate(t.rows)
        if (mark is None or not r[mark]) and sum(r[c] is not None for c in cols) > 2
    ]  # fmt: skip
    if len(cols) < 3 or len(rows) < MIN_RULE_ROWS:
        return [], set(), set()

    def value(i: int, c: int) -> float | None:
        v = t.rows[i][c]
        return float(v) if isinstance(v, int | float) else None

    tries: list[tuple[str, tuple[int, ...], Any]] = []
    for z in cols:
        rest = [c for c in cols if c != z]
        for x, y in itertools.combinations(rest, 2):
            tries.append((f"{t.columns[x]} x {t.columns[y]}", (z, x, y), lambda v: v[0] * v[1]))
        for n in (2, 3, len(rest)):
            for parts in itertools.combinations(rest, n) if n <= len(rest) else ():
                for signs in (
                    itertools.product((1, -1), repeat=n - 1) if n < 4 else [(1,) * (n - 1)]
                ):
                    name = t.columns[parts[0]] + "".join(
                        f" {'+' if g > 0 else '-'} {t.columns[c]}"
                        for g, c in zip(signs, parts[1:], strict=True)
                    )
                    tries.append(
                        (name, (z, *parts),
                         lambda v, s=(1, *signs): sum(a * b for a, b in zip(s, v, strict=True)))
                    )  # fmt: skip
    rules: list[str] = []
    fits: set[tuple[int, int]] = set()
    breaks: set[tuple[int, int]] = set()
    for name, used, work in dict.fromkeys(tries):
        good: list[int] = []
        bad: list[int] = []
        for i in rows:
            v = [value(i, c) for c in used]
            if any(x is None for x in v):
                continue
            want = work(v[1:])
            near = abs(want - v[0]) <= max(0.011 * (len(used) - 1), 1e-6 * abs(want))
            (good if near else bad).append(i)
        telling = {t.rows[i][used[0]] for i in good}
        if len(good) < MIN_RULE_ROWS or len(telling) < 3 or len(good) < 3 * len(bad):
            continue
        if any(len({t.rows[i][c] for i in good}) < 2 for c in used):  # a column of 0 or 1
            continue
        rules.append(f"{t.columns[used[0]]} = {name}")
        fits |= {(i, c) for i in good for c in used}
        breaks |= {(i, c) for i in bad for c in used}
    return rules, fits, breaks - fits


def check_scanned(block: dict[str, Any], t: TypedTable) -> tuple[set[str], set[str], list[str]]:
    """Compare the numbers of a scanned table with each other.

    Returns (numbers confirmed by the arithmetic, numbers that do not fit, the rules used) and
    updates the ``unclear`` cells of the block. No number is changed.
    """
    rules, fits, breaks = row_rules(t)
    wrong = total_mismatches(t)
    mark = t.columns.index(TOTAL_COLUMN) if TOTAL_COLUMN in t.columns else None
    totals = [i for i, r in enumerate(t.rows) if mark is not None and r[mark]]
    for c, name in enumerate(t.columns):
        if c == mark or t.types[c] not in ("BIGINT", "DOUBLE") or len(totals) != 1:
            continue
        column = {(i, c) for i in range(totals[0] + 1) if t.rows[i][c] is not None}
        if name in wrong:
            rules.append(f"{name}: total")
            breaks |= column - fits
        elif totals[0] > 1 and len(column) == totals[0] + 1:
            rules.append(f"{name}: total")
            fits |= column
    breaks -= fits
    marked = {(int(y), int(x)) for y, x in block.get("unclear") or []}

    def place(cell: tuple[int, int]) -> tuple[int, int]:
        return t.first_data_row + cell[0], t.cells[cell[1]]

    def written(places: set[tuple[int, int]]) -> set[str]:
        rows = block["rows"]
        return {rows[y][x] for y, x in places if y < len(rows) and x < len(rows[y]) and rows[y][x]}

    good, bad = {place(c) for c in fits}, {place(c) for c in breaks}
    marked = (marked | bad) - good
    if marked:
        block["unclear"] = sorted([y, x] for y, x in marked)
    else:
        block.pop("unclear", None)
    unsure = written(marked)
    return written(good) - unsure, unsure, rules


def structure_score(flags: list[str]) -> float:
    """1.0 for a clean table, lower for each structural defect."""
    return max(0.0, round(1.0 - sum(_FLAG_WEIGHTS.get(f, 0.1) for f in flags), 2))


def detect_tables(
    grid: list[list[str]], header_rows_hint: int = 0, min_rows: int = 1
) -> tuple[list[TypedTable], list[str]]:
    """Detect typed tables in a grid. ``header_rows_hint`` > 0 trusts the parser's header.

    Returns (tables, free_text). Short text-only blocks (titles, notes) become the caption
    of the next table, or free text when no table follows.
    """
    tables: list[TypedTable] = []
    width = max((len(r) for r in grid), default=0)
    grid = [r + [""] * (width - len(r)) for r in grid]
    pending: list[str] = []
    free_text: list[str] = []
    for start, seg in _segments(grid):
        single_value_rows = all(len({c.strip() for c in r if c.strip()}) <= 1 for r in seg)
        if header_rows_hint == 0 and not _has_data(seg) and len(seg) <= 3 and single_value_rows:
            pending += [" ".join(dict.fromkeys(c.strip() for c in r if c.strip())) for r in seg]
            continue
        i = 0
        caption: list[str] = pending
        pending = []
        while i < len(seg) and _is_title_row(seg[i]) and len(seg) - i > 1:
            caption.append(next(c.strip() for c in seg[i] if c.strip()))
            i += 1
        if header_rows_hint > 0:
            n_head = min(header_rows_hint, len(seg) - i)
        else:
            profile = _body_profile(seg[i:])
            if any(k in ("number", "date") for k in profile):
                n_head = 0
                while (
                    i + n_head < len(seg) - 1
                    and n_head < MAX_HEADER_ROWS
                    and _is_header_like(seg[i + n_head], profile)
                ):
                    n_head += 1
            else:  # all-text table: the first row is the header
                n_head = 1 if len(seg) - i > 1 else 0
        header = seg[i : i + n_head]
        body = seg[i + n_head :]
        if len(body) < min_rows:
            continue
        cols_used = [j for j in range(width) if any(r[j].strip() for r in header + body)]
        names = _unique(
            [
                " / ".join(dict.fromkeys(h[j].strip() for h in header if h[j].strip()))
                for j in cols_used
            ]
        )
        types = []
        for j in cols_used:
            kinds = {cell_kind(r[j]) for r in body} - {"empty"}
            if kinds <= {"number"} and kinds:
                nums = [parse_number(r[j]) for r in body if cell_kind(r[j]) == "number"]
                types.append("DOUBLE" if any(isinstance(n, float) for n in nums) else "BIGINT")
            elif kinds == {"date"}:
                types.append("DATE")
            else:
                types.append("VARCHAR")
        rows: list[list[Any]] = []
        totals = 0
        for r in body:
            vals: list[Any] = []
            for j, t in zip(cols_used, types, strict=True):
                cell = r[j]
                if not cell.strip():
                    vals.append(None)
                elif t in ("BIGINT", "DOUBLE"):
                    vals.append(parse_number(cell))
                elif t == "DATE":
                    vals.append(parse_date(cell))
                else:
                    vals.append(cell.strip())
            first_text = next((c for c in r if c.strip()), "")
            is_total = bool(_TOTAL.match(first_text.strip()))
            totals += is_total
            rows.append([*vals, is_total])
        flags = structure_flags(names, body)
        tables.append(
            TypedTable(
                [*names, TOTAL_COLUMN],
                [*types, "BOOLEAN"],
                rows,
                [[h[j] for j in cols_used] for h in header],
                caption,
                start + i + n_head,
                totals,
                structure_score(flags),
                flags,
                cols_used,
            )
        )
    free_text += pending
    return tables, free_text


def schema_description(table: TypedTable, *, name: str, source: str, max_samples: int = 3) -> str:
    """Human/LLM-readable description used by text-to-SQL (Phase 4)."""
    lines = [f'Table "{name}" from {source}.']
    if table.caption:
        lines.append("Title: " + " | ".join(table.caption))
    if table.structure_flags:
        lines.append(
            "WARNING: table structure is unreliable ("
            + ", ".join(table.structure_flags)
            + "). Values may be misaligned; do not aggregate without checking the original page."
        )
    lines.append(f"{len(table.rows)} rows. Columns:")
    for j, (col, typ) in enumerate(zip(table.columns, table.types, strict=True)):
        if col == TOTAL_COLUMN:
            lines.append(
                f'- "{col}" BOOLEAN: true for totals rows ({table.total_rows}); '
                "exclude them when aggregating"
            )
            continue
        samples = [str(r[j]) for r in table.rows if r[j] is not None][:max_samples]
        lines.append(f'- "{col}" {typ}; e.g. {", ".join(samples)}')
    return "\n".join(lines)
