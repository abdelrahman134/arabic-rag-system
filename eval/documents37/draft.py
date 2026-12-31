"""Write the 60 frozen questions of Phase 37 (each in English and Arabic) without the author of
the code.

One hosted model reads parts of the documents (their own text, not what the application made of
it) and writes a question with everything a right answer must contain, each with an exact quote.
Code checks that the quotes are really there. A second model then judges the question against the
same text. Only public and invented documents are sent. The script prints counts only.

    python -m eval.documents37.draft compare summary list table library none
    python -m eval.documents37.draft freeze
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import sys
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
import yaml

from eval.documents37.fetch import FILES, ROOT, sources

HERE = Path(__file__).parent
CACHE = HERE / "drafts.jsonl"
OUT = HERE / "questions.yaml"
# the daily number of requests per model is small: DRAFT_AUTHOR=openai/gpt-oss-20b for a part
AUTHOR = os.environ.get("DRAFT_AUTHOR", "openai/gpt-oss-120b")
READER = os.environ.get("DRAFT_READER", "qwen/qwen3.8-27b")
WANT = {"compare": 15, "summary": 10, "list": 10, "table": 10, "library": 5, "none": 10}
_WORD = re.compile(r"[A-Za-z]{3,}|[\u0621-\u064a]{3,}|\d+")

RULES = """You write test questions for a document assistant used by office staff. Rules:
- Every question stands alone and names the document(s) the way a colleague would, never "the
  text", "the passage" or "the excerpt". Never mention page or article numbers in it.
- "en" is natural English, "ar" is natural Modern Standard Arabic asking exactly the same.
- "points" are the things a right answer must contain, each a short fact in English and Arabic
  with the numbers or names that matter. "quote" is copied EXACTLY, 6 to 20 words in a row, from
  the text, in its own language. "file" is the file label given above that text.
Reply with one JSON object only."""


def norm(text: str) -> str:
    text = re.sub(r"[\u064b-\u065f\u0640\u200e\u200f]", "", text)
    text = re.sub("[أإآ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.findall(r"\w+", text.lower()))


@lru_cache(maxsize=64)
def pages(name: str) -> tuple[str, ...]:
    """The text of a file, page by page (Word: in parts of 3,000 characters)."""
    p = FILES / name
    if p.suffix == ".pdf":
        import pypdfium2

        d = pypdfium2.PdfDocument(str(p))
        return tuple(x.get_textpage().get_text_range() for x in d)
    from docx import Document

    text = "\n".join(x.text for x in Document(str(p)).paragraphs if x.text.strip())
    return tuple(text[i : i + 3000] for i in range(0, len(text), 3000))


def name_of(doc: str) -> str:
    return next(s["name"] for s in sources() if s["id"] == doc)


def arabic(text: str) -> bool:
    return len(re.findall("[\u0621-\u064a]", text)) > len(re.findall("[A-Za-z]", text))


def window(doc: str, start: int, chars: int) -> str:
    """Whole pages from ``start`` (0-based) on, at least one, at most ``chars``."""
    out = ""
    for t in pages(name_of(doc))[start:]:
        if out and len(out) + len(t) > chars:
            break
        out += t[:chars] + "\n"
    return out


def size(doc: str) -> int:
    return 9000 if arabic(window(doc, 3, 3000)) else 17000


def nearest(doc: str, text: str, chars: int) -> int:
    """The page of ``doc`` that shares the most rare words with ``text``."""
    ps = [Counter(_WORD.findall(norm(t))) for t in pages(name_of(doc))]
    df = Counter(w for p in ps for w in p)
    want = set(_WORD.findall(norm(text)))

    def score(p: Counter[str]) -> float:
        return sum(math.log(len(ps) / df[w] + 1) for w in p if w in want) / math.sqrt(sum(p.values()) + 50)

    return max(range(2, len(ps)), key=lambda i: score(ps[i]))


def ask(key: str, model: str, prompt: str, system: str = RULES) -> dict[str, Any] | None:
    """One cached call; the proxy adds the key. None: no usable JSON."""
    if CACHE.exists():
        for line in CACHE.read_text("utf-8").splitlines():
            r = json.loads(line)
            if r["key"] == key:
                return r["reply"] if isinstance(r["reply"], dict) else None
    heat = 0.6
    for _ in range(14):
        try:
            r = httpx.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": "Bearer set-by-the-proxy"},
                json={"model": model, "temperature": heat if model == AUTHOR else 0,
                      "max_tokens": 980 if "qwen" in model else 2600,
                      "reasoning_effort": "low" if "gpt-oss" in model else "none",
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": prompt}]},
                timeout=180,
            )  # fmt: skip
        except httpx.HTTPError:
            time.sleep(20)
            continue
        if r.status_code == 200:
            break
        if r.status_code == 400:
            heat += 0.15
            time.sleep(3)
            continue
        if r.status_code == 413:
            return None
        if r.status_code not in (429, 500, 502, 503):
            raise SystemExit(f"stopped at {key}: HTTP {r.status_code} {r.text[:200]}")
        wait = float(r.headers.get("retry-after", 20))
        if wait > 1500:
            raise SystemExit(f"limit reached at {key}: again in {wait:.0f} s")
        time.sleep(min(wait, 900) + 1)
    else:
        return None
    reply = json.loads(r.json()["choices"][0]["message"]["content"])
    with CACHE.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"key": key, "model": model, "reply": reply}, ensure_ascii=False) + "\n")
    return reply if isinstance(reply, dict) else None


def judged(key: str, item: dict[str, Any], text: str, extra: str = "") -> bool:
    """The second model reads the same text and accepts or rejects the question."""
    shown = {k: item[k] for k in ("en", "ar", "points")}
    r = ask(
        key + ":read", READER,
        f"{text}\n\nQUESTION AND EXPECTED POINTS:\n{json.dumps(shown, ensure_ascii=False)}\n\n"
        "Judge strictly. supported: every point is stated by the text. complete: the points "
        "answer the whole question and nothing important is missing. clear: the question can be "
        "understood without seeing the text and names its document. same: the Arabic question "
        f"asks exactly the same as the English one.{extra} "
        'Reply {"supported": bool, "complete": bool, "clear": bool, "same": bool}',
        "You check test questions against a text. Reply with one JSON object only.",
    )  # fmt: skip
    return bool(r) and all(r.get(k) is True for k in ("supported", "complete", "clear", "same"))


def _pairs(text: str) -> set[tuple[str, str]]:
    """Neighbouring words: a line break or a hyphen in the file must not reject a quote."""
    w = norm(text).split()
    return set(zip(w, w[1:], strict=False))


def usable(item: Any, parts: dict[str, str], least: int) -> bool:
    """Well-formed, and the quotes are really in the text they are said to come from."""
    if not isinstance(item, dict) or not item.get("en") or not arabic(str(item.get("ar") or "")):
        return False
    pts = item.get("points")
    if not isinstance(pts, list) or len(pts) < least:
        return False
    texts = {k: _pairs(v) for k, v in parts.items()}
    good = []
    for p in pts:
        if not isinstance(p, dict) or not p.get("en") or not p.get("ar"):
            return False
        q = _pairs(str(p.get("quote") or ""))
        label = str(p.get("file") or "").strip()
        where = [k for k in texts if len(q) >= 3 and len(q & texts[k]) >= 0.85 * len(q)]
        if where:
            good.append(p | {"file": label if label in where else where[0]})
    item["points"] = good
    return len(good) >= least and len(good) >= 0.7 * len(pts)


def one(kind: str, key: str, parts: dict[str, str], task: str, least: int, more: str = "") -> dict[str, Any] | None:
    text = "\n\n".join(f'=== FILE "{k}" ===\n{v}' for k, v in parts.items())
    form = '{"en": "...", "ar": "...", "points": [{"en": "...", "ar": "...", "file": "...", "quote": "..."}]}'
    item = ask(key, AUTHOR, f"{text}\n\nTASK: {task}\nForm: {form}")
    if item is None or not usable(item, parts, least):
        return None
    if not judged(key, item, text, more):
        return None
    files = list(dict.fromkeys(p["file"] for p in item["points"]))
    return {"type": kind, "en": item["en"], "ar": item["ar"], "files": files, "points": item["points"]}


E25, E03, SYR = "labour_law_egypt_2025", "labour_law_egypt_2003", "labour_law_syria"
DUCK, PIPE, GEN = "ntsb_mar2001", "ntsb_mir2401", "ntsb_mar2101"
GEO, FIRE = "ntsb_mir2315", "ntsb_mir2434"
EGC, JOC = "constitution_egypt_en", "constitution_jordan_en"
PAIRS = [(E25, E03), (E25, SYR), (EGC, JOC), (E03, E25), (DUCK, PIPE), (SYR, E25), (EGC, JOC),
         (E25, E03), (GEN, GEO), (SYR, E03), (JOC, EGC), (E03, E25), (DUCK, FIRE), (GEN, PIPE),
         (E25, SYR), (GEO, FIRE), (EGC, JOC), (E25, E03), (DUCK, GEN), (E03, SYR), (JOC, EGC)]  # fmt: skip


def compare(n: int) -> dict[str, Any] | None:
    a, b = PAIRS[n % len(PAIRS)]
    rnd = random.Random(f"compare{n}")
    chars = size(a) // 2
    i = rnd.randrange(3, max(4, len(pages(name_of(a))) - 3))
    left = window(a, i, chars)
    j = nearest(b, left, chars)
    parts = {name_of(a): left, name_of(b): window(b, j, chars)}
    return one("compare", f"compare{n}", parts,
               "Write ONE question that compares the two documents on one concrete matter that BOTH "
               "texts settle (a duration, an amount, a condition, a cause, a competence). Give one "
               "or two points for each document. If the texts settle nothing in common, choose "
               "the closest matter on which each says something.", 2,
               " Both documents must be covered by the points, or complete is false.")  # fmt: skip


SUMMARY = [E25, "ppp2026_overview_en", DUCK, "yemen_irrigation_sep_ar", EGC, PIPE, "ppp2026_overview_ar",
           GEN, SYR, JOC, E03, GEO, "nca_corporate_policy_ar", "nca_risk_policy_ar"]  # fmt: skip


def summary(n: int) -> dict[str, Any] | None:
    doc = SUMMARY[n % len(SUMMARY)]
    ps, zones = pages(name_of(doc)), 6
    each = size(doc) // zones
    late = n // len(SUMMARY)  # another round reads other samples
    starts = [min(1 + late + i * len(ps) // zones, len(ps) - 1) for i in range(zones)]
    text = "\n[...]\n".join(window(doc, s, each) for s in starts)
    return one("summary", f"summary{n}", {name_of(doc): text},
               "These are samples from the beginning, the middle and the end of one document. Write "
               "ONE request for a summary of the whole document (short, natural). points: the 5 to 7 "
               "main things a good summary of the whole document must mention, taken from at least "
               "four different samples, no details.", 4,
               " For complete, it is enough that the points are main topics of the document.")  # fmt: skip


LISTS = [E25, PIPE, "yemen_irrigation_sep_ar", EGC, E03, DUCK, SYR, "ppp2026_overview_en", GEN,
         "nca_corporate_policy_ar", JOC, "ppp2026_overview_ar", E25, PIPE, EGC, SYR]  # fmt: skip


def lists(n: int) -> dict[str, Any] | None:
    doc = LISTS[n % len(LISTS)]
    rnd = random.Random(f"list{n}")
    parts = {name_of(doc): window(doc, rnd.randrange(2, max(3, len(pages(name_of(doc))) - 4)), size(doc))}
    return one("list", f"list{n}", parts,
               "Write ONE question that asks for ALL items of something, whose full answer is a list "
               "of 5 to 12 items, preferably spread over several paragraphs or pages of this text. "
               "Limit the question so that the document has no further items elsewhere. One point "
               "for each item.", 5)  # fmt: skip


def none(n: int) -> dict[str, Any] | None:
    docs = [E25, DUCK, "yemen_irrigation_sep_ar", EGC, PIPE, SYR, "ppp2026_overview_en", GEN, E03, JOC,
            "nca_risk_policy_ar", "ppp2026_overview_ar", FIRE, GEO]  # fmt: skip
    doc = docs[n % len(docs)]
    rnd = random.Random(f"none{n}")
    text = window(doc, rnd.randrange(2, max(3, len(pages(name_of(doc))) - 3)), size(doc) // 2)
    r = ask(f"none{n}", AUTHOR,
            f'=== FILE "{name_of(doc)}" ===\n{text}\n\nTASK: Write ONE question that a reader of this '
            "document could well ask, about the same subject, but that this document certainly does "
            "not answer (a detail, a figure or a person it would not contain). It must sound as "
            'normal as an answerable one. Form: {"en": "...", "ar": "...", "words_en": ["5 search '
            'words"], "words_ar": ["5 search words"]}')  # fmt: skip
    if not r or not r.get("en") or not arabic(str(r.get("ar"))):
        return None
    ask_for = " ".join([r["en"], r["ar"], *map(str, r.get("words_en") or []), *map(str, r.get("words_ar") or [])])
    near = "\n\n".join(window(doc, nearest(doc, ask_for, 0) + d, size(doc) // 3) for d in (0,))
    v = ask(f"none{n}:read", READER,
            f'=== FILE "{name_of(doc)}" ===\n{text[: size(doc) // 2]}\n[...]\n{near}\n\nQUESTION (en): '
            f'{r["en"]}\nQUESTION (ar): {r["ar"]}\n\nReply {{"answered": bool, "partly": bool, "same": '
            'bool, "clear": bool}: answered / partly: the text answers it fully / in part; same: both '
            "wordings ask the same; clear: understandable alone.",
            "You check test questions against a text. Reply with one JSON object only.")  # fmt: skip
    if not v or v.get("answered") or v.get("partly") or not v.get("same") or not v.get("clear"):
        return None
    return {"type": "none", "en": r["en"], "ar": r["ar"], "files": [], "points": []}


def _tables() -> list[dict[str, Any]]:
    """Tables of the documents, as text; ``two``: it goes on on the next page."""
    return json.loads((ROOT / "data/eval37/tables.json").read_text("utf-8"))  # type: ignore[no-any-return]


def table(n: int) -> dict[str, Any] | None:
    pool = _tables()
    two = [t for t in pool if t["two"]]
    rest = [t for t in pool if not t["two"]]
    random.Random(37).shuffle(two)
    random.Random(38).shuffle(rest)
    side, k = (two, n // 2) if n % 2 == 0 else (rest, n // 2)
    if k >= 3 * len(side):  # at most three questions about one table
        return None
    t = side[k % len(side)]
    form = ("needs rows from BOTH pages" if t["two"] else "needs several rows")
    task = (f"This is one table{' that goes on on the next page' if t['two'] else ''}. Write ONE question "
            "about it that needs a calculation or a search over its rows (how many, total, highest, lowest, average, "
            f"which one) and {form}. The question must say which document it means and what the table "
            "is about. Exactly one point with the result; count carefully.")  # fmt: skip
    r = one("table", f"table{n}", {t["file"]: t["text"]}, task, 1,
            " Work out the result yourself, step by step in your head; supported is false when "
            "yours is different.")  # fmt: skip
    return r and r | {"pages": t["pages"], "two_pages": t["two"]}


LIBRARY = {
    "count": "how many documents there are in the library altogether",
    "excel": "which Excel files there are",
    "labour": "which labour laws there are in the library (their titles)",
    "ntsb": "which ship or boat accident reports of the NTSB (titles beginning with MAR or MIR) there are",
    "month": "how many files were added this month",
    "word": "how many Word files there are",
}


def library(n: int) -> dict[str, Any] | None:
    keys = list(LIBRARY)
    if n >= len(keys):
        return None
    r = ask(f"library{n}", AUTHOR,
            f"A user of a document library wants to know {LIBRARY[keys[n]]}. Write the question as "
            'they would type it. Form: {"en": "...", "ar": "..."}')  # fmt: skip
    return r and {"type": "library", "en": r["en"], "ar": r["ar"], "files": [], "points": [], "truth": keys[n]}


def main(kinds: list[str]) -> None:
    make = {"compare": compare, "summary": summary, "list": lists, "none": none, "table": table, "library": library}
    for kind in kinds:
        got: list[dict[str, Any]] = []
        for n in range(int(os.environ.get("DRAFT_TRIES", "70"))):
            if len(got) >= WANT[kind]:
                break
            try:
                r = make[kind](n)
            except IndexError:
                break
            if r and kind == "table" and sum(x["two_pages"] == r["two_pages"] for x in got) >= 5:
                r = None
            if r and r["en"] not in [x["en"] for x in got]:
                got.append({"id": f"{kind[:3]}{len(got) + 1:02d}", **r})
            print(kind, "tried", n + 1, "kept", len(got), flush=True)
        (HERE / f".part_{kind}.yaml").write_text(yaml.safe_dump(got, allow_unicode=True, sort_keys=False, width=200), "utf-8")


def freeze() -> None:
    every = [x for k in WANT for x in yaml.safe_load((HERE / f".part_{k}.yaml").read_text("utf-8"))]
    OUT.write_text(yaml.safe_dump(every, allow_unicode=True, sort_keys=False, width=200), "utf-8")
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    (HERE / "FROZEN.sha256").write_text(f"{digest}  questions.yaml\n", "utf-8")
    print(Counter(x["type"] for x in every), digest[:12])


if __name__ == "__main__":
    freeze() if sys.argv[1:] == ["freeze"] else main(sys.argv[1:])
