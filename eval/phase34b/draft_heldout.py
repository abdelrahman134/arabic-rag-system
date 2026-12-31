"""Write the Phase 34b held-out questions without the author of the code.

One hosted model chooses what to ask and words it; a second one checks every wording against
the known answer. Nobody who changes the code reads the result: this script prints counts only.
The file was frozen (``FROZEN.sha256``) and committed before any Phase 34b change to the application.

    python -m eval.phase34b.draft_heldout
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import yaml

from eval.ssb.synthetic import truth as T

HERE = Path(__file__).parent
CACHE = HERE / "heldout_drafts.jsonl"
AUTHOR, CHECKER = "qwen/qwen3.8-27b", "openai/gpt-oss-120b"
#: tables of each batch: the ones with more columns are asked more often
BATCHES = [
    "positions", "vessel_events", "area_contacts", "ship_sightings", "tracked_vessels",
    "military_contacts and screening", "positions", "vessel_events", "area_contacts",
    "ship_sightings", "tracked_vessels", "positions", "area_contacts", "vessel_events",
]  # fmt: skip
PER_BATCH, MEANINGS = 8, 60

ABOUT = {
    "positions": "AIS position reports of the tracked vessels over time (speed in knots)",
    "tracked_vessels": "register of the 14 vessels that are tracked",
    "vessel_events": "events and alerts raised for tracked vessels",
    "area_contacts": "OTHER ships that were observed in the monitored area, not the tracked ones",
    "military_contacts": "military / naval ships seen on AIS",
    "ship_sightings": "reported sightings of naval ships at places, from posts",
    "screening": "sanctions / identity screening records",
}


def schema() -> str:
    lines = []
    for t, (rows, cols) in T.ASKABLE.items():
        lines.append(f"TABLE {t}: {ABOUT[t]}")
        for c in cols:
            have = [T._cell(t, c, r) for r in T.tables()[rows]]
            have = [x for x in have if x is not None]
            kinds = sorted(set(have), key=str)
            if c == "name" and t == "area_contacts":
                shown = "ship names"
            elif len(kinds) <= 20:
                shown = " | ".join(map(str, kinds))
            else:
                shown = f"{min(have)} .. {max(have)}"
            lines.append(f"  {c}: {shown}")
    return "\n".join(lines)


ASKS = """"ask" is one of
  count: how many rows. count_different: how many different values of "column" (column may be
    vessel, ship, day, flag, ...). per: number of rows for each value of "by" (a column, or day,
    or month; optional "top": n for the n largest). list: the names of the matching ships.
  max | min | avg | sum of a numeric "column". first_date | last_date (tables with a date).
  only for positions, with one or two vessels in where: distance (km travelled), longest_gap
    (longest silence between two reports), gaps_longer_than with "hours": h.
"where" is a list of [column, op, value] with op = | > | >= | < | <= | in | between
  (between and in take a list; dates are "YYYY-MM-DD")."""


def as_items(reply: Any) -> dict[str, Any]:
    """The models sometimes leave the outer object out."""
    return {"items": reply} if isinstance(reply, list) else dict(reply)


def ask(
    key: str, model: str, system: str, prompt: str, temperature: float
) -> dict[str, Any]:
    """One cached call."""
    if CACHE.exists():
        for line in CACHE.read_text("utf-8").splitlines():
            r = json.loads(line)
            if r["key"] == key:
                return as_items(r["reply"])
    for wait in (10, 30, 60, 60, 60, 0):
        r = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ.get('LLM_API_KEY', '')}"},
            json={"model": model, "temperature": temperature,
                  "response_format": {"type": "json_object"},
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": prompt}]},
            timeout=180,
        )  # fmt: skip
        if r.status_code == 200:
            break
        if not wait or r.status_code not in (400, 413, 429, 500, 503):
            raise SystemExit(f"stopped at {key}: HTTP {r.status_code} {r.text[:300]}")
        time.sleep(min(90.0, float(r.headers.get("retry-after", wait))))
    reply = json.loads(r.json()["choices"][0]["message"]["content"])
    with CACHE.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps({"key": key, "model": model, "reply": reply}, ensure_ascii=False)
            + "\n"
        )
    return as_items(reply)


def usable(spec: dict[str, Any]) -> str:
    """Why the known answer cannot be used (empty: it can)."""
    try:
        t = T.query(spec)
    except Exception as exc:  # noqa: BLE001 - the author wrote something unanswerable
        return type(exc).__name__
    if spec["ask"] in ("max", "min") and len(t["names"]) != 1:
        return "tie"
    if spec["ask"] == "count" and t["numbers"] == [0]:
        return "nothing"
    if not 1 <= len(t["numbers"]) + len(t["dates"]) + len(t["names"]) <= 20:
        return "size"
    top = spec.get("top")
    if top:
        full = sorted(T.query({**spec, "top": None})["numbers"], reverse=True)
        if len(full) > top and full[top - 1] == full[top]:
            return "tie"
    if any(v is None for _, _, v in spec.get("where") or []):
        return "null"
    return ""


def masked(q: str) -> str:
    return re.sub(r"\W+", " ", q).strip().lower()


def known_wordings() -> set[str]:
    """Every question that was written before, as plain words."""
    out: set[str] = set()
    root = HERE.parent
    for p in [*root.glob("ssb/synthetic/*.yaml"), *root.glob("phase34/*.yaml")]:
        out |= {masked(x) for x in re.findall(r'"([^"]{8,})"|- (.{8,})', p.read_text("utf-8"))
                for x in x if x}  # fmt: skip
    return out


def main() -> None:
    old = known_wordings()
    seen: set[str] = set()
    why: Counter[str] = Counter()
    good: list[dict[str, Any]] = []
    style = (
        "You are an operations officer who writes test questions for an assistant over a ship "
        "database. Reply with JSON only."
    )
    for b, table in enumerate(BATCHES):
        a = ask(
            f"write:{b}", AUTHOR, style,
            f"{schema()}\n\n{ASKS}\n\nInvent {PER_BATCH} different things a user would really want "
            f"to know from: {table}. Mix easy and harder ones, with and without conditions; use "
            f"values that exist above. This is batch {b + 1} of {len(BATCHES)}: avoid the obvious "
            "first ideas. For each write 3 English and 3 Arabic questions with clearly different "
            "wording: formal, casual, short keyword style; in Arabic mix Modern Standard, Egyptian "
            "and Gulf wording, and write places, countries and ship types in Arabic, but keep "
            "Latin vessel names. A question must say everything that the query holds and nothing "
            "more, and it must be clear which kind of record is meant. Never use column names. "
            '{"items": [{"query": {"table": "..", "ask": "..", "column": "..", "by": "..", '
            '"where": []}, "en": ["..", "..", ".."], "ar": ["..", "..", ".."]}, ..]}',
            0.9,
        )  # fmt: skip
        rows = []
        for x in a.get("items", []):
            try:
                spec = {k: v for k, v in x["query"].items() if v not in (None, "", [])}
                spec["where"] = x["query"].get("where") or []
                key = json.dumps(spec, sort_keys=True, ensure_ascii=False)
                bad = "repeated" if key in seen else usable(spec)
                seen.add(key)
                qs = [str(q) for q in [*x["en"][:3], *x["ar"][:3]]]
            except (KeyError, TypeError, AttributeError, ValueError):
                bad = "form"
            if bad or len(qs) != 6:
                why[bad or "form"] += 1
                continue
            rows.append((spec, qs))
        if not rows:
            continue
        listing = "\n".join(
            json.dumps({"item": i, "query": s, "questions": dict(enumerate(qs))},
                       ensure_ascii=False)
            for i, (s, qs) in enumerate(rows)
        )  # fmt: skip
        c = ask(
            f"check:{b}", CHECKER,
            "You check test questions strictly. Reply with JSON only.",
            f"{schema()}\n\n{ASKS}\n\nFor every item decide for each of its 6 questions (0-5) "
            "whether a careful person who knows the tables would understand exactly this query "
            "from the question: same records, same conditions, same grouping, same limit, nothing "
            "added or lost (check > against >=, and that the kind of record is clear), and whether "
            f"the Arabic is correct and natural.\n{listing}\n\n"
            '{"items": [{"item": 0, "right": [numbers of the questions that pass]}, ..]}',
            0.0,
        )  # fmt: skip
        right = {
            int(r["item"]): {int(k) for k in r["right"]} for r in c.get("items", [])
        }
        for i, (spec, qs) in enumerate(rows):
            ok = [
                k
                for k in sorted(right.get(i, set()))
                if k < 6 and masked(qs[k]) not in old
            ]
            en, ar = [qs[k] for k in ok if k < 3], [qs[k] for k in ok if k >= 3]
            if len(en) < 2 or len(ar) < 2:
                why["wording"] += 1
                continue
            good.append(
                {"table": spec["table"], "truth": ["query", spec], "en": en, "ar": ar}
            )
        print("batch", b, "usable so far:", len(good), flush=True)
    print("left out:", dict(why))
    # the same number of wordings for every meaning, tables in turn
    by: dict[str, list[dict[str, Any]]] = {}
    for g in good:
        by.setdefault(g.pop("table"), []).append(g)
    out: list[dict[str, Any]] = []
    while len(out) < MEANINGS and any(by.values()):
        for t in list(by):
            if by[t] and len(out) < MEANINGS:
                g = by[t].pop(0)
                out.append({"id": f"n{len(out):02d}", "m": {}, "truth": g["truth"],
                            "en": g["en"][:2], "ar": g["ar"][:2]})  # fmt: skip
    print("meanings:", len(out), "questions per language:", 2 * len(out))
    print("tables:", Counter(r["truth"][1]["table"] for r in out))
    print("asks:", Counter(r["truth"][1]["ask"] for r in out))
    (HERE / "ssb_heldout2.yaml").write_text(
        "# HELD OUT: never read and never tune on these. Written by a hosted model, checked by\n"
        "# another one; the Arabic was not reviewed by a native speaker.\n"
        + yaml.safe_dump(out, allow_unicode=True, sort_keys=False, width=1000),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
