"""The example bank of Phase 35: the old development examples with the words that state each
condition, and the balanced examples of ``examples.txt``.

PYTHONPATH=backend:. python -m eval.phase35.build_bank [--check]
``--check`` lets a second model read every new wording and lists those it reads differently
(they are written to ``examples_dropped.txt`` and left out). No held-out set is read.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import httpx
from app.understanding.examples import BANK
from app.understanding.meaning import Meaning
from app.understanding.slots import extract
from app.understanding.store import store_from_rows
from app.understanding.values import ValueIndex, find, words_of

from eval.phase35 import draft, plan_examples
from eval.phase35 import truth as T
from eval.phase35.to_meaning import meaning
from eval.ssb.synthetic import build_examples
from eval.ssb.synthetic.generate import build

HERE = Path(__file__).parent
DROPPED = HERE / "examples_dropped.txt"
READERS = (
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
)  # the second reads what the first could not
TABLES = {"fixes": "positions", "vessels": "tracked", "events": "events",
          "area_contacts": "contacts", "ais_contacts": "military", "sightings": "sightings",
          "screening": "screening"}  # fmt: skip
_MARK = re.compile(r"\{(\w+):([^}]*)\}")
#: words before a number that belong to the condition ("longer than 24 hours")
_AMOUNT = (
    r"(?:\b(?:longer|more|greater|larger|less|faster|over|above|exceeding|within|after|before|"
    r"in|at|than|least|most|of|a|أكثر|أكتر|أطول|الأطول|أكبر|أقل|تزيد|تتجاوز|تجاوز|فوق|بعد|قبل|"
    r"ضمن|خلال|في|حدود|من|على|لأكثر|بعد|حتى)\s+)*[<>]?\s*"
)
#: how the older examples say the conditions that hold neither a value nor a number
_SAID = {
    "inside_eez": r"(?:in(?:side)?|within|currently in|located in|داخل|جوه|في|ضمن|بـ)?\s*"
    r"(?:the\s+)?(?:Egypt(?:ian|'s)?\s+)*(?:the\s+)?(?:exclusive\s+)?(?:economic\s+(?:zone|waters)|EEZ)"
    r"(?:\s+of Egypt)?|(?:داخل|جوه|في|ضمن)?\s*(?:المنطقة|المياه)\s+الاقتصادية(?:\s+(?:المصرية|لمصر))?",
    "dest_is_egypt": r"(?:bound for|heading to|going to|on their way to|sailing for|to)\s+(?:an\s+)?"
    r"Egypt(?:ian port)?|destination is Egyptian|(?:متجهة إلى|رايحة|المتوجهة إلى)\s+(?:موانئ\s+)?ل?مصر"
    r"|وجهتها ميناء مصري",
    "kind": r"dest_changed|change its declared destination|تغيرت وجهة|غيرت وجهتها|غيرت PEARL KARIM وجهتها",
    "severity": r"المصنفة تحذيرًا",
    "class": r"طلع عليه عقوبات",
    "flag": r"flag PA|العلم PA|flying LR|بعلم LR",
}


def whole(q: str, a: int, b: int) -> str:
    """The match, extended to complete words ("و60" -> "و60", "24" -> "24h")."""
    while a > 0 and not q[a - 1].isspace() and q[a - 1] not in "(<>":
        a -= 1
    while b < len(q) and q[b].isalnum():
        b += 1
    return q[a:b].strip()


def quote(q: str, c: dict[str, str], links: Any) -> str:
    """The words of an older example that state one condition."""
    hit = next((x for x in links.link(q) if x.says(c["field"], c["value"])), None)
    if hit is not None:
        return str(hit.words)
    if c["field"] in _SAID and (m := re.search(_SAID[c["field"]], q, re.IGNORECASE)):
        return whole(q, m.start(), m.end())
    n = c["value"]
    if re.fullmatch(r"[\d.]+", n):
        t = q.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
        if m := re.search(_AMOUNT + rf"{re.escape(n)}(?!\d)(?:\s*(?:hours?|h|km|minutes?|knots?|ساعة|ساعات|كم|دقيقة|عقدة)\b)?", t, re.IGNORECASE):  # fmt: skip
            return whole(q, m.start(), m.end())
        if n == "24" and (m := re.search(r"(?:more than|over) a day|أكثر من يوم", q)):
            return m.group(0)
    return ""


def index() -> ValueIndex:
    t = build()
    with store_from_rows({v: t[k] for k, v in TABLES.items()}) as st:
        return ValueIndex(st.values)


def new_rows() -> list[dict[str, Any]]:
    """The wordings of ``examples.txt`` with their queries."""
    plan = plan_examples.plan()
    out = []
    for line in (HERE / "examples.txt").read_text("utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, text = line.split(" ", 1)
        marks = dict(_MARK.findall(text))
        out.append(
            {"id": key, "q": _MARK.sub(r"\2", text), "marks": marks, "query": plan[int(key[1:])]["query"]}
        )  # fmt: skip
    return out


def said(row: dict[str, Any]) -> list[str]:
    """The marked words, one for each filter in the order of ``to_meaning``."""
    out: list[str] = []
    dates = 0
    for i, (c, op, v) in enumerate(row["query"].get("where") or [], start=1):
        if c == "date" or (c == "vessel" and op in ("=", "in")):
            dates += 1
            continue
        many = len(v) if op in ("in", "not_in", "between") else 1
        marks = row["marks"]
        got = [marks[str(n)] for n in range(i, i + many) if str(n) in marks]
        got = got or [marks["1"]] if "1" in marks else got
        out += got if len(got) == many else got[:1] * many
    return out


def check(rows: list[dict[str, Any]], reader: str) -> list[dict[str, Any]]:
    """Wordings that ``reader`` does not read as the question they were written for."""
    bad = []
    cache = HERE / f".examples_check_{reader[-4:].strip('-')}.jsonl"
    done = {}
    if cache.exists():
        done = {
            r["key"]: r["reply"]
            for r in map(json.loads, cache.read_text("utf-8").splitlines())
        }
    parts = [rows[i : i + 12] for i in range(0, len(rows), 12)]
    for part in parts:  # grows: a part without a usable reply is asked again in halves
        start = part[0]["id"]
        prompt = (
            f"{draft.schema()}\n\n{draft.ASKS}\n\nWrite the query that each question asks for. If "
            "a question is unclear, unnatural or bad Arabic, give null as its query.\n"
            + "\n".join(f"{n}. {r['q']}" for n, r in enumerate(part))
            + '\n{"items": [{"n": 0, "query": {...}}, ..]}'
        )
        if prompt not in done:
            r = None
            for t in (0.0, 0.2, 0.4, 0.4, 0.4):
                r = httpx.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": "Bearer set-by-the-proxy"},
                    json={"model": reader, "temperature": t, "max_tokens": 3500,
                          "reasoning_effort": "low", "response_format": {"type": "json_object"},
                          "messages": [{"role": "system", "content": "You turn questions into "
                                        "queries. Reply with JSON only."},
                                       {"role": "user", "content": prompt}]},
                    timeout=120,
                )  # fmt: skip
                if r.status_code == 200:
                    break
                import time

                time.sleep(min(70.0, float(r.headers.get("retry-after", 5)) + 1))
            if r is None or r.status_code != 200:
                print("not checked:", start, r and r.status_code, r and r.text[:200])
                if r is not None and r.status_code == 400 and len(part) > 2:
                    parts += [part[: len(part) // 2], part[len(part) // 2 :]]
                continue
            done[prompt] = draft.as_items(
                json.loads(r.json()["choices"][0]["message"]["content"])
            )
            with cache.open("a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {"key": prompt, "reply": done[prompt]}, ensure_ascii=False
                    )
                    + "\n"
                )
        items = done[prompt].get("items", [])
        read = {str(x.get("n")): x.get("query") for x in items if isinstance(x, dict)}
        for n, row in enumerate(part):
            got = read.get(str(n))
            try:
                ok = bool(got) and draft.same(
                    T.answer(draft.clean(got)), T.answer(row["query"])
                )
            except Exception:  # noqa: BLE001 - no usable reading
                ok = False
            if not ok:
                bad.append(
                    f"{row['id']} {row['q']}\n    read as {json.dumps(got, ensure_ascii=False)}"
                )
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    rows = new_rows()
    if a.check:
        print(flush=True)
        bad = check(rows, READERS[0])
        print(
            len(bad), "of", len(rows), "not confirmed by the first reader", flush=True
        )
        bad = check(bad, READERS[1])
        print(len(bad), "not confirmed by either")
        for r in bad:
            print(
                f"{r['id']} {r['q']}\n    read as {json.dumps(r['read'], ensure_ascii=False)}"
            )
        return 0
    drop = set()
    if DROPPED.exists():
        drop = {x.strip() for x in DROPPED.read_text("utf-8").splitlines() if x.strip()}
    build_examples.main()
    links, entities = index(), build_examples.fixture_index()
    old = [json.loads(x) for x in BANK.read_text("utf-8").splitlines()]
    missing = 0
    for r in old:
        for c in r["m"].get("filters", []):
            words = quote(r["q"], c, links)
            c.pop("said", None)
            if not find(words, words_of(r["q"])):
                missing += 1
                print("no words:", r["group"], c, r["q"])
                continue
            c["from"] = words
    out = list(old)
    for row in rows:
        if f"{row['id']} {row['q']}" in drop:
            continue
        m: Meaning = meaning(row["query"], said(row), row["marks"].get("h", ""))
        linked = entities.link(extract(row["q"]))
        if m.vessels and len(linked.mentions) == len(m.vessels):
            m.vessels = [x.text for x in linked.mentions]
        for c in m.filters:
            if not find(c.said, words_of(row["q"])):
                at = row["q"].find(c.said)  # with an attached "and"
                c.said = whole(row["q"], at, at + len(c.said)) if at >= 0 else c.said
            if not find(c.said, words_of(row["q"])):
                missing += 1
                print("no words:", row["id"], c, row["q"])
        out.append(
            {
                "q": row["q"],
                "masked": linked.masked,
                "lang": "ar" if re.search(r"[\u0621-\u064a]", row["q"]) else "en",
                "group": row["id"],
                "numbers": linked.numbers,
                "m": m.model_dump(
                    exclude_defaults=True, exclude_none=True, by_alias=True
                ),
            }
        )
    BANK.write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out), "utf-8"
    )
    print(len(out), "examples;", missing, "conditions without words")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
