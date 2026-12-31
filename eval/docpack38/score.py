"""Score the readings of the 30 scans against scan_truth.json.

    python -m eval.docpack38.score FILE.jsonl [FILE2.jsonl ...] [--errors]

- cell right: the same text in the same row and column. Arabic and Western digits, thousands
  separators, letter variants (أ/ا, ى/ي, ة/ه) and spaces around punctuation do not matter.
- number cells: right, missing (no number), wrong with a warning, wrong without a warning.
- a combined heading over two rows is accepted in either form (see HEADINGS).
- lines: each true line must stand in one piece in the text, and in the true order.
- under a stamp: right number, or a warning that names it as unclear.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
UNCLEAR = re.compile(r"غير واضح|unclear|\[\?\]", re.IGNORECASE)
#: Same meaning, other words, for the two tables whose heading has two rows.
HEADINGS = {
    "Budget H1": ["First half Budget"], "Spent H1": ["First half Spent"],
    "Budget H2": ["Second half Budget"], "Spent H2": ["Second half Spent"],
    **{f"سعر الوحدة – العرض {x}": [f"سعر الوحدة (جنيه) العرض {x}"] for x in ("الأول", "الثاني", "الثالث")},
}
_DIGITS = {ord(c): str(i % 10) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹")}
_LETTERS = str.maketrans("أإآٱىةـ", "اااايه ")


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKC", t).translate(_DIGITS).replace("٬", ",").replace("٫", ".")
    t = "".join(c for c in t if unicodedata.category(c) not in ("Mn", "Cf"))
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t.translate(_LETTERS).lower())
    t = re.sub(r"[–—-]+", "-", t).replace("،", ",")
    t = re.sub(r"\s*([-/(),.:%])\s*", r"\1", t)
    return re.sub(r"\s+", " ", t).strip(" .,:|")


def numbers(t: str) -> list[str]:
    return re.findall(r"\d+(?:[./:-]\d+)*", norm(t))


def is_number(t: str) -> bool:
    """A value cell: digits, perhaps with letters of a code, but not a phrase."""
    return bool(re.search(r"\d", t)) and " " not in t.strip()


def bare(t: str) -> str:
    return re.sub(r"\D", "", norm(t))


def same(true: str, got: str) -> bool:
    return norm(got) in {norm(x) for x in [true, *HEADINGS.get(true, [])]}


def text_of(row: dict[str, Any]) -> str:
    out = []
    for b in row["blocks"]:
        if b.get("rows"):
            out += [" ".join(c for c in r if c) for r in b["rows"]]
        out.append(b.get("text") or "")
    return "\n".join(x for x in out if x)


def _grid(row: dict[str, Any], want: int) -> tuple[list[list[str]], set[tuple[int, int]]]:
    """The largest table and its unclear cells; two heading rows are written as one."""
    tables = [b for b in row["blocks"] if b.get("rows")]
    if not tables:
        return [], set()
    b = max(tables, key=lambda b: sum(len(r) for r in b["rows"]))
    rows = [list(r) for r in b["rows"]]
    marked = {(int(r), int(c)) for r, c in b.get("unclear") or []}
    if len(rows) == want + 1 and len(rows[0]) == len(rows[1]):
        first = [
            y if not x.strip() or x == y else x if not y.strip() else f"{x} {y}"
            for x, y in zip(rows[0], rows[1], strict=True)
        ]
        rows = [first, *rows[2:]]
        marked = {(max(0, r - 1), c) for r, c in marked}
    return rows, marked


def cells(t: dict[str, Any], row: dict[str, Any]) -> tuple[Counter[str], list[str]]:
    c: Counter[str] = Counter()
    bad: list[str] = []
    rows, marked = _grid(row, len(t["cells"]))
    warned = {bare(x) for x in row.get("uncertain") or []}
    for i, line in enumerate(t["cells"]):
        for j, true in enumerate(line):
            got = rows[i][j] if i < len(rows) and j < len(rows[i]) else ""
            value = is_number(true)
            c["cells"] += 1
            c["numbers"] += value
            flagged = (i, j) in marked or bool(UNCLEAR.search(got)) or (bare(got) in warned and bare(got) != "")
            if same(true, got):
                c["right"] += 1
                c["right_marked"] += flagged
                continue
            what = "text"
            if value or (not true and numbers(got)):
                what = "missing" if not numbers(got) else "warned" if flagged else "wrong"
                c[what] += 1
            bad.append(f"{t['id']} [{i},{j}] {what}: {true!r} -> {got!r}")
    return c, bad


def place(line: str, text: str) -> tuple[float, int]:
    """How well a line stands in one piece in the text, and where."""
    a, b = norm(line), norm(text)
    if a in b:
        return 1.0, b.index(a)
    m = SequenceMatcher(None, a, b, autojunk=False).find_longest_match()
    start = max(0, m.b - m.a - 10)
    part = b[start : start + len(a) + 20]
    hit = sum(x.size for x in SequenceMatcher(None, a, part, autojunk=False).get_matching_blocks())
    return hit / max(1, len(a)), m.b - m.a


def lines(t: dict[str, Any], row: dict[str, Any]) -> tuple[Counter[str], list[str]]:
    c: Counter[str] = Counter()
    text = text_of(row).replace("\n", " ")
    found = [(place(x, text), x) for x in t["lines"]]
    good = [(at, x) for (score, at), x in found if score >= 0.85]
    c["lines"], c["lines_found"] = len(found), len(good)
    ats = [at for at, _ in good]
    c["pages"] = 1
    c["order"] = int(len(good) == len(found) and ats == sorted(ats))
    bad = [f"{t['id']} line {s:.2f}: {x[:70]}" for (s, _), x in found if s < 0.85]
    # "482 615" (a telephone number) is one number written with a space
    close = re.sub(r"(?<=\d) (?=\d)", "", norm(text))
    seen = {bare(y) for x in [*numbers(text), *numbers(close)] for y in [x, *x.split("-")]}
    warned = {bare(x) for x in row.get("uncertain") or []}
    known = {bare(n) for x in [*t["lines"], *(c for r in t["cells"] for c in r)] for n in numbers(x)}
    for x in t["important_numbers"]:
        c["important"] += 1
        c["important_found"] += bare(x) in seen
        if bare(x) not in seen:
            bad.append(f"{t['id']} number not found: {x}")
    if not t["cells"]:
        for n in numbers(text):
            if bare(n) not in known and len(bare(n)) > 1 and not any(bare(n) in k for k in known):
                c["invented_warned" if bare(n) in warned else "invented"] += 1
                bad.append(f"{t['id']} not on the page: {n}{' (warned)' if bare(n) in warned else ''}")
    for x in t["covered_by_stamp"]:
        ok, mark = bare(x) in seen, bool(warned) or bool(UNCLEAR.search(text))
        c["stamps"] += 1
        c["stamp_right"] += ok
        c["stamp_marked"] += mark and not ok
        if not ok:
            bad.append(f"{t['id']} under the stamp {x}: {'marked unclear' if mark else 'WRONG, no warning'}")
    return c, bad


def table(rows: dict[str, dict[str, Any]], errors: bool) -> dict[str, Any]:
    truth = json.loads((HERE / "scan_truth.json").read_text())
    sums: dict[str, Counter[str]] = defaultdict(Counter)
    for t in truth:
        row = rows.get(t["id"])
        if row is None:
            print("not read:", t["id"])
            continue
        c, bad = lines(t, row)
        if t["cells"]:
            c2, bad2 = cells(t, row)
            c, bad = c + c2, bad + bad2
        c["scans"], c["seconds"] = 1, row["seconds"]
        names = [t["kind"], f"{t['kind']} {t['lang']}", f"{t['kind']} damage {t['damage']}"]
        if t["cells"]:
            names.append("table damage 1-2" if t["damage"] < 3 else "table damage 3 ")
        for name in names:
            sums[name] += c
        if errors:
            print(*bad, sep="\n")

    def pct(a: int, b: int) -> str:
        return f"{100 * a / b:.1f}%" if b else "-"

    for name, c in sorted(sums.items()):
        out = [f"{name:<18} scans {c['scans']}", f"{c['seconds'] / c['scans']:.0f} s/page"]
        if c["cells"]:
            out += [
                f"cells {c['right']}/{c['cells']} {pct(c['right'], c['cells'])}",
                f"numbers {c['numbers']}: missing {c['missing']}, wrong+warning {c['warned']}, "
                f"WRONG {c['wrong']} ({pct(c['wrong'], c['numbers'])}), right but marked {c['right_marked']}",
            ]
        out.append(f"lines {c['lines_found']}/{c['lines']}, order {c['order']}/{c['pages']}")
        if c["important"]:
            out.append(f"numbers {c['important_found']}/{c['important']}, not on page {c['invented']} (+{c['invented_warned']} warned)")
        if c["stamps"]:
            out.append(f"stamp right {c['stamp_right']}, marked {c['stamp_marked']} of {c['stamps']}")
        print(" | ".join(out))
    return {k: dict(v) for k, v in sums.items()}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--errors", action="store_true")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    rows = {}
    for f in a.files:
        for x in f.read_text().splitlines():
            r = json.loads(x)
            rows[r["id"]] = r
    sums = table(rows, a.errors)
    if a.out:  # one row for each cell, in the form of the other tests
        out = []
        for name, c in sums.items():
            if name in ("table ar", "table en"):
                marked = c.get("warned", 0) + c.get("missing", 0)
                count = {"right": c["right"], "asked": marked}
                count["wrong"] = c["cells"] - c["right"] - marked
                row = {"lang": name[-2:], "seconds": c["seconds"] / c["scans"]}
                out += [
                    row | {"passed": v == "right", "verdict": v} for v, n in count.items() for _ in range(n)
                ]
        a.out.write_text(json.dumps({"rows": out}))


if __name__ == "__main__":
    sys.exit(main())
