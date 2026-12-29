"""Draw balanced example queries from the table definitions: every table, every structure.

The structure and the values come from a seeded random choice, not from a person and not from
any question set. ``python -m eval.phase35.plan_examples`` prints them; the wordings are in
``examples.yaml``.
"""

from __future__ import annotations

import json
import random
from typing import Any

from eval.phase35 import truth as T

CATEGORY = {
    "positions": ["vessel"],
    "tracked_vessels": ["flag", "ship_type", "destination", "origin"],
    "vessel_events": ["kind", "severity", "vessel"],
    "area_contacts": ["flag", "destination"],
    "military_contacts": ["navy", "destination"],
    "ship_sightings": ["navy", "place", "vessel_type", "confidence", "ship"],
}
NUMBERS = {
    "positions": [("speed", ">", 14)],
    "tracked_vessels": [("built", "<", 2008), ("dwt", ">", 60000), ("gt", "<", 40000)],
    "vessel_events": [],
    "area_contacts": [("built", ">=", 2005), ("times_observed", ">=", 30), ("length", ">", 200), ("speed", "<", 5)],
    "military_contacts": [("speed", ">", 10)],
    "ship_sightings": [],
}  # fmt: skip
FLAGS = {"tracked_vessels": ["bound_for_egypt"], "area_contacts": ["bound_for_egypt", "inside_eez", "inside_canal"]}  # fmt: skip
DATES = {
    "positions": ["2026-11-16", "2026-11-22"],
    "vessel_events": ["2026-12-01", "2026-12-10"],
    "ship_sightings": ["2026-10-01", "2026-10-31"],
}
STRUCTURES = (
    "filter+per", "two filters", "different", "or", "not", "top", "per", "or+per", "not+per",
    "at least",
)  # fmt: skip


def one(table: str, structure: str, r: random.Random) -> dict[str, Any]:
    cats = CATEGORY[table]

    def value(c: str) -> Any:
        return r.choice(sorted(T.values(table, c), key=str))

    def condition(but: str = "") -> list[Any]:
        kinds: list[list[Any]] = [
            [c, "=", value(c)] for c in cats if c not in (but, "vessel")
        ]
        kinds += [list(n) for n in NUMBERS[table]]
        kinds += [[f, "=", True] for f in FLAGS.get(table, [])]
        if table in DATES:
            kinds.append(["date", "between", DATES[table]])
        return r.choice(kinds)

    by = r.choice(
        [*cats, *(["day"] if table in ("positions", "vessel_events") else [])]
    )
    if structure == "per":
        return {"table": table, "ask": "per", "by": by, "where": []}
    if structure == "filter+per":
        return {"table": table, "ask": "per", "by": by, "where": [condition(by)]}
    if structure == "two filters":
        a = condition()
        b = condition(a[0])
        while b[0] == a[0]:
            b = condition(a[0])
        return {
            "table": table,
            "ask": r.choice(["count", "count", "list"]),
            "where": [a, b],
        }
    if structure == "different":
        col = r.choice([c for c in cats if c != "vessel"] or ["vessel"])
        return {"table": table, "ask": "count_different", "column": col, "where": r.choice([[], [condition(col)]])}  # fmt: skip
    if structure in ("or", "or+per"):
        col = r.choice(cats)
        two = r.sample(sorted(T.values(table, col), key=str), 2)
        w = [[col, "in", two]]
        if structure == "or":
            return {"table": table, "ask": "count", "where": w}
        other = r.choice([c for c in cats if c != col] or ["day"])
        return {"table": table, "ask": "per", "by": other, "where": w}
    if structure in ("not", "not+per"):
        col = r.choice(cats)
        w = [[col, "!=", value(col)]]
        if structure == "not":
            return {"table": table, "ask": "count", "where": w}
        other = r.choice([c for c in cats if c != col] or ["day"])
        return {"table": table, "ask": "per", "by": other, "where": w}
    if structure == "top":
        nums = [n[0] for n in NUMBERS[table] if n[0] not in ("speed",)]
        if nums and r.random() < 0.5:
            return {"table": table, "ask": "top", "column": r.choice(nums), "top": r.choice([3, 4, 5]), "where": r.choice([[], [condition()]])}  # fmt: skip
        return {"table": table, "ask": "per", "by": by, "top": r.choice([1, 2, 3]), "where": [condition(by)]}  # fmt: skip
    return {"table": table, "ask": "per", "by": by, "having": [r.choice([">", ">="]), r.choice([2, 3, 5, 8, 10])], "where": []}  # fmt: skip


def plan() -> list[dict[str, Any]]:
    r = random.Random(3535)
    out: list[dict[str, Any]] = []
    seen = set()
    for table in CATEGORY:
        for structure in STRUCTURES:
            for _ in range(400):
                q = json.loads(
                    json.dumps(one(table, structure, r)).replace(
                        "BLUE HERON", "LINA MARINE"
                    )
                )  # two ships are called BLUE HERON
                k = json.dumps(q, sort_keys=True)
                try:
                    kind, v = T.answer(q)
                except T.Bad:
                    continue
                size = len(v) if kind in ("pairs", "names") else 1
                if k in seen or v == 0 or not 1 <= size <= 20:
                    continue
                seen.add(k)
                out.append({"structure": structure, "query": q})
                break
    return out


if __name__ == "__main__":
    for i, p in enumerate(plan()):
        print(f"x{i:02d}", p["structure"], json.dumps(p["query"], ensure_ascii=False))
