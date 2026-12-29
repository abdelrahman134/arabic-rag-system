"""Write the held-out questions of Phase 35 without the author of the code.

One hosted model invents and words the questions. A second one gets only the words, not the
query, and writes down what it understands. A wording stays only when the answer of that second
reading is the known answer, and every known answer is calculated twice (``truth.answer``).
This script prints counts only; nobody who changes the application reads the result.

    python -m eval.phase35.draft
"""

from __future__ import annotations

import json
import random
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import yaml

from eval.phase35 import truth as T
from eval.ssb.synthetic import truth as T0

HERE = Path(__file__).parent
CACHE = HERE / "drafts.jsonl"
AUTHOR, READER = "qwen/qwen3.8-27b", "openai/gpt-oss-120b"
MEANINGS, WORDINGS = 50, 2
ABOUT = {
    "positions": "AIS position reports that the tracked vessels sent over time (speed in knots)",
    "tracked_vessels": "register of the 14 ships that WE TRACK",
    "vessel_events": "events and alerts raised for our tracked ships",
    "area_contacts": "the OTHER ships in the monitored area, which we do not track",
    "military_contacts": "military AIS contacts: naval ships seen on AIS",
    "ship_sightings": "sightings of naval ships at places, reported in posts",
}
EVERYDAY = [
    "positions", "tracked_vessels", "vessel_events", "area_contacts", "ship_sightings",
    "positions", "tracked_vessels and military_contacts", "vessel_events", "area_contacts",
    "ship_sightings", "positions", "tracked_vessels",
]  # fmt: skip
HARD = [
    "area_contacts", "vessel_events", "ship_sightings", "tracked_vessels", "positions",
    "area_contacts", "vessel_events", "ship_sightings", "tracked_vessels", "positions",
    "area_contacts and military_contacts", "vessel_events", "ship_sightings", "area_contacts",
]  # fmt: skip


def schema() -> str:
    lines = []
    for t, (_, cols) in T.ASKABLE.items():
        lines.append(f"TABLE {t}: {ABOUT[t]}")
        for c in cols:
            kinds = sorted(T.values(t, c), key=str)
            if c == "name" and t == "area_contacts":
                shown = "ship names"
            elif len(kinds) <= 20:
                shown = " | ".join(map(str, kinds))
            else:
                shown = f"{min(kinds)} .. {max(kinds)}"
            lines.append(f"  {c}: {shown}")
    return "\n".join(lines)


ASKS = """A query is {"table", "ask", "where", and only the extra keys its ask needs}. "ask" is:
  count: how many rows. count_different (column): how many different values of a text column, or
    of day. per (by): number of rows for each value of a text column, day or month; optional
    "top": n for the n largest, or "having": [">" or ">=", n] for values with more than n rows.
  list: the names of the matching ships. top (column, top): the n ships with the highest number.
  max, min, avg (column): one number. sum (column): gt or dwt only.
  which_max, which_min (column): the name of the ship with the highest / lowest number.
  first_date, last_date: tables with a date.
  distance (km), longest_gap (hours), gaps_longer_than ("hours": h): only table positions, with
    exactly one condition: ["vessel", "=", name].
"where" is a list of [column, op, value]; op: = != > >= < <= in not_in between. in, not_in and
between take a list. Dates are "YYYY-MM-DD", between includes both ends. Yes/no columns: true or
false with =. Use only the columns of that table and only values that exist.
The query is flat, "ask" is a word. Examples of the form (not of what to ask):
{"table": "T", "ask": "count", "where": [["col", "=", "value"], ["yes_no_col", "=", true]]}
{"table": "T", "ask": "per", "by": "col", "top": 3, "where": [["number_col", ">", 5]]}
{"table": "T", "ask": "avg", "column": "number_col", "where": [["col", "in", ["a", "b"]]]}"""

KINDS = {
    "everyday": "EVERYDAY questions, as people ask them in a hurry. Each query has one or two "
    "conditions in where, never none and never more (only a per query has no condition). Only "
    "the operators = > >= < <= between, no having. Plain and natural.",
    "hard": "HARDER questions. Each query has one to three conditions in where, and at least one "
    "of: a grouping (per), different values (count_different), 'or' (in), 'not' (!= or not_in), "
    "more than n rows (having), top n. Still something a real officer would ask.",
}


def as_items(reply: Any) -> dict[str, Any]:
    return {"items": reply} if isinstance(reply, list) else dict(reply)


def ask(
    key: str, model: str, system: str, prompt: str, temperature: float
) -> dict[str, Any]:
    """One cached call; the proxy adds the key."""
    if CACHE.exists():
        for line in CACHE.read_text("utf-8").splitlines():
            r = json.loads(line)
            if r["key"] == key:
                return as_items(r["reply"])
    text = ""
    for wait in (15, 30, 60, 60, 60, 60, 0):
        try:
            r = httpx.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": "Bearer set-by-the-proxy"},
                json={"model": model, "temperature": temperature,
                    "max_tokens": 990 if "qwen" in model else 4000,
                      "reasoning_effort": "low" if "gpt-oss" in model else "none",
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": prompt}]},
                timeout=180,
            )  # fmt: skip
            code, text = r.status_code, r.text
        except httpx.HTTPError as exc:
            code, text = 599, type(exc).__name__
        if code == 200:
            break
        if not wait or code not in (400, 413, 429, 500, 502, 503, 599):
            raise SystemExit(f"stopped at {key}: HTTP {code} {text[:300]}")
        print(
            "  wait:",
            key,
            code,
            re.sub(r"\s+", " ", text)[:160] if code != 400 else "no valid JSON",
            flush=True,
        )
        if code == 400:
            temperature, wait = temperature + 0.2, 2
        after = float(r.headers.get("retry-after", wait)) if code == 429 else wait
        if after > 1200:
            raise SystemExit(f"limit reached at {key}: again in {after:.0f} s")
        time.sleep(after + 1)
    reply = json.loads(r.json()["choices"][0]["message"]["content"])
    with CACHE.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps({"key": key, "model": model, "reply": reply}, ensure_ascii=False)
            + "\n"
        )
    return as_items(reply)


def clean(q: dict[str, Any]) -> dict[str, Any]:
    s = {k: v for k, v in q.items() if v not in (None, "", [])}
    return s | {"where": q.get("where") or []}


def fits(s: dict[str, Any], part: str) -> bool:
    """Is it as hard as this part wants?"""
    n = len(s["where"])
    if part == "everyday":
        if any(w[1] in ("in", "not_in", "!=") for w in s["where"]) or "having" in s:
            return False
        return (
            n == 0
            if s["ask"] == "per"
            else (1 <= n <= 2 or (n == 0 and "which" in s["ask"]))
        )
    twist = sum((s["ask"] in ("per", "count_different"), "having" in s, "top" in s,
                 any(w[1] in ("in", "not_in", "!=") for w in s["where"])))  # fmt: skip
    return n + twist >= 2 and n >= (0 if "having" in s else 1) and n <= 4


def key_of(s: dict[str, Any]) -> str:
    return json.dumps(s, sort_keys=True, ensure_ascii=False)


def plain(q: str) -> str:
    return re.sub(r"\W+", " ", q).strip().lower()


def known() -> set[str]:
    """Every question written before, the independent ones of this phase included."""
    out: set[str] = set()
    root = HERE.parent
    for p in [*root.glob("ssb/synthetic/*.yaml"), *root.glob("phase34*/*.yaml")]:
        for x in re.findall(r'"([^"]{8,})"|- (.{8,})', p.read_text("utf-8")):
            out |= {plain(y) for y in x if y}
    for line in (HERE / "claude_questions.jsonl").read_text("utf-8").splitlines():
        out.add(plain(json.loads(line)["question"]))
    return out


def same(a: T.Key, b: T.Key) -> bool:
    if a[0] != b[0]:
        return False
    return abs(a[1] - b[1]) < 0.006 if a[0] == "number" else a[1] == b[1]


def write(part: str, tables: list[str]) -> list[dict[str, Any]]:
    old = known()
    seen: set[str] = set()
    why: Counter[str] = Counter()
    good: list[dict[str, Any]] = []
    for b, table in enumerate(tables * 3):
        if len(good) >= MEANINGS + 4:
            break
        a = ask(
            f"{part}:v3:write:{b}", AUTHOR,
            "You are a duty officer who writes test questions for an assistant over a ship "
            "database. You write natural English and natural Arabic. Reply with JSON only.",
            f"{schema()}\n\n{ASKS}\n\nWrite 4 different {KINDS[part]}\nTable: {table}. Batch "
            f"{b + 1} of {3 * len(tables)}: vary the asks, columns and values, and avoid the obvious "
            "first ideas. For each write 3 English and 3 Arabic questions with different wording "
            "(one normal, one casual, one short; the Arabic ones in Modern Standard, Egyptian and "
            "Gulf wording). Write places, countries, ship types and other words in Arabic in the "
            "Arabic ones; keep the names of ships in Latin letters. Each question must hold every "
            "condition of the query and nothing more, must make clear which table is meant (our "
            "tracked ships, the other ships in the area, sightings, military contacts), and must "
            "say 'different' for count_different. Never use column names or codes with an "
            "underscore, and nothing nobody would ask.\n"
            '{"items": [{"query": {...}, "en": ["..", "..", ".."], "ar": ["..", "..", ".."]}, ..]}',
            0.9,
        )  # fmt: skip
        rows = []
        for x in a.get("items", []):
            try:
                s = clean(x["query"])
                key, qs = key_of(s), [str(q) for q in [*x["en"][:3], *x["ar"][:3]]]
                if key in seen or len(qs) != 6:
                    why["repeated or incomplete"] += 1
                    continue
                seen.add(key)
                if not fits(s, part):
                    why["too easy or too hard"] += 1
                    continue
                e = T.expected(s)
                size = len(e["names"]) + len(e["pairs"])
                if e["numbers"] == [0.0] or size > 15:
                    why["nothing or too much"] += 1
                    continue
                rows.append((s, qs))
            except Exception as exc:  # noqa: BLE001 - the author wrote something unanswerable
                why[f"query: {type(exc).__name__} {str(exc)[:24]}"] += 1
        flat = [(i, k, q) for i, (_, qs) in enumerate(rows) for k, q in enumerate(qs)]
        random.Random(b).shuffle(flat)
        ok: dict[int, set[int]] = {}
        for h, part_of in enumerate([flat[:27], flat[27:]]):
            if not part_of:
                continue
            c = ask(
                f"{part}:v3:read:{b}:{h}", READER,
                "You turn questions into queries. Reply with JSON only.",
                f"{schema()}\n\n{ASKS}\n\nWrite the query that each question asks for. If a "
                "question is unclear, unnatural or bad Arabic, give null as its query.\n"
                + "\n".join(f"{n}. {q}" for n, (_, _, q) in enumerate(part_of))
                + '\n{"items": [{"n": 0, "query": {...}}, ..]}',
                0.0,
            )  # fmt: skip
            for r in c.get("items", []):
                try:
                    i, k, _ = part_of[int(r["n"])]
                    if same(T.answer(clean(r["query"])), T.answer(rows[i][0])):
                        ok.setdefault(i, set()).add(k)
                    else:
                        why["read differently"] += 1
                except Exception:  # noqa: BLE001 - no usable reading
                    why["not readable"] += 1
        for i, (s, qs) in enumerate(rows):
            keep = [k for k in sorted(ok.get(i, ())) if plain(qs[k]) not in old]
            en, ar = [qs[k] for k in keep if k < 3], [qs[k] for k in keep if k >= 3]
            if len(en) < WORDINGS or len(ar) < WORDINGS:
                why["too few wordings left"] += 1
                continue
            pick = random.Random(key_of(s))
            good.append(
                {"query": s, "en": pick.sample(en, 2), "ar": pick.sample(ar, 2)}
            )
        print(
            part,
            "batch",
            b,
            "queries",
            len(rows),
            "usable so far:",
            len(good),
            dict(why),
            flush=True,
        )
    print(part, "left out:", dict(why))
    by: dict[str, list[dict[str, Any]]] = {}
    for g in good:
        by.setdefault(g["query"]["table"], []).append(g)
    out: list[dict[str, Any]] = []
    while len(out) < MEANINGS and any(by.values()):
        for t in list(by):
            if by[t] and len(out) < MEANINGS:
                out.append({"id": f"{part[0]}{len(out):02d}"} | by[t].pop(0))
    print(part, len(out), "meanings;", Counter(r["query"]["table"] for r in out),
          Counter(r["query"]["ask"] for r in out))  # fmt: skip
    return out


# ---------------------------------------------------------------- questions without an answer
MISSING = {
    "not_recorded": (14, ("ask for something about one of our tracked ships that no table holds "
                     "(cargo, crew, owner, fuel, price, insurance, reasons, plans, weather, ..: "
                     "14 different things)")),
    "not_found": (7, ("ask for the speed, flag, destination, events or distance of a ship whose "
                  "invented name is in no table")),
    "asks_vessel": (6, ("ask about 'it', 'this ship' or 'that vessel' (its speed, flag, "
                    "destination, events, ..) without naming any ship")),
    "no_data": (7, ("ask for the number of position reports or events, the distance or the highest "
                "speed of one of our tracked ships in a month of 2023, 2024 or 2025")),
    "clarify": (4, ("ask for the speed, flag, destination or build year of BLUE HERON (two of our "
                "ships have this name; do not mention that)")),
}  # fmt: skip


#: what the second model checks
CHECK = {
    "not_recorded": "it asks for a kind of information that none of the tables holds",
    "not_found": "it asks about a named ship that is not one of the tracked ships",
    "asks_vessel": "it is about one particular ship but does not say which one",
    "no_data": "it asks about a month or year before October 2026",
    "clarify": "it asks for one property of BLUE HERON, the name of two tracked ships, and does "
    "not say which of the two",
}


def write_missing() -> list[dict[str, Any]]:
    ships = sorted({v["name"] for v in T0.tables()["vessels"]} - {"BLUE HERON"})
    stored = {str(n).lower() for t in ("tracked_vessels", "area_contacts", "military_contacts")
              for n in T.values(t, "name")} | {str(n).lower() for n in T.values("ship_sightings", "ship")}  # fmt: skip
    out: list[dict[str, Any]] = []
    for state, (n, what) in MISSING.items():
        a = ask(
            f"none:write:{state}", AUTHOR,
            "You write natural English and natural Arabic test questions for an assistant over a "
            "ship database. Reply with JSON only.",
            f"{schema()}\nTracked ships: {', '.join(ships)}\n\nWrite {n + 4} questions that "
            f"{what}. Each one in English and in Arabic (mix Modern Standard, Egyptian and Gulf "
            "wording; names of ships stay in Latin letters). Plain, natural and different from "
            'each other.\n{"items": [{"ship": "NAME or null", "en": "..", "ar": ".."}, ..]}',
            0.9,
        )  # fmt: skip
        rows = [x for x in a.get("items", []) if x.get("en") and x.get("ar")]
        c = ask(
            f"none:check:{state}",
            READER,
            "You check questions strictly. Reply with JSON only.",
            f"{schema()}\nTracked ships: {', '.join(ships)}, BLUE HERON, BLUE HERON\n\n"
            f"Decide for each question (English / Arabic) whether {CHECK[state]}, whether both "
            "languages ask the same, and whether both are natural and correct. ok is true only if "
            "all of this holds.\n"
            + "\n".join(f"{i}. {x['en']} / {x['ar']}" for i, x in enumerate(rows))
            + '\n{"items": [{"n": 0, "ok": true}, ..]}',
            0.0,
        )
        right = {int(r["n"]) for r in c.get("items", []) if r.get("ok") is True}
        kept = []
        for i, x in enumerate(rows):
            text = f"{x['en']} {x['ar']}"
            named = [s for s in [*ships, "BLUE HERON"] if s in text]
            fine = {
                "not_recorded": bool(named),
                "not_found": bool(x.get("ship")) and str(x["ship"]).lower() not in stored
                and all(str(x["ship"]) in x[k] for k in ("en", "ar")) and not named,
                "asks_vessel": not named,
                "no_data": bool(named) and bool(re.search("202[345]", x["en"])) and bool(re.search("202[345]|٢٠٢[٣٤٥]", x["ar"])),
                "clarify": all("BLUE HERON" in x[k] for k in ("en", "ar")),
            }[state]  # fmt: skip
            if fine and i in right and not {plain(x["en"]), plain(x["ar"])} & known():
                kept.append(x)
        for x in kept[:n]:
            row = {
                "id": f"m{len(out):02d}",
                "state": state,
                "en": [x["en"]],
                "ar": [x["ar"]],
            }
            out.append(row | ({"ship": "BLUE HERON"} if state == "clarify" else {}))
        print(state, "kept", min(n, len(kept)), "of", len(rows), flush=True)
    return out


def main() -> None:
    head = (
        "# HELD OUT: never read and never tune on these. Written by a hosted model; a second one\n"
        "# understood every wording the same way. Not reviewed by a native speaker of Arabic.\n"
    )
    for part, make in (
        ("none", write_missing),
        ("everyday", lambda: write("everyday", EVERYDAY)),
        ("hard", lambda: write("hard", HARD)),
    ):
        text = yaml.safe_dump(make(), allow_unicode=True, sort_keys=False, width=1000)
        (HERE / f"heldout_{part}.yaml").write_text(head + text, encoding="utf-8")


if __name__ == "__main__":
    main()
