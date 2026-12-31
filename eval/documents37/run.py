"""The 60 document questions of Phase 37 in English and Arabic: what reaches the model, and the
answers.

    python -m eval.documents37.run check --plan truth   (no language model)
    python -m eval.documents37.run ask --out FILE --minutes 120
    python -m eval.documents37.run score FILE [FILE ...]

``check`` runs the application with a stand-in for the language model that only keeps the
prompts: did the passage with the answer get into them? ``--plan truth`` gives it the right
documents to look in, ``--plan none`` nothing. ``ask`` uses the real model and measures its own
plans. Neither prints a question or an answer; ``score`` prints counts by type and language.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).parent
QUESTIONS = HERE / "questions.yaml"
#: The first reading of a question for each kind (what the understanding step returns).
TASK = {"compare": "compare", "summary": "summary", "list": "list", "table": "table", "none": "fact", "fact": "fact"}
KINDS = ("compare", "summary", "list", "table", "library", "none", "fact")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


#: The questions of another folder in the same form: ``--set docpack38``.
SET = "documents37"


def items() -> list[dict[str, Any]]:
    questions = QUESTIONS if SET == "documents37" else HERE.parent / SET / "questions.yaml"
    digest = hashlib.sha256(questions.read_bytes()).hexdigest()
    if digest not in (questions.parent / "FROZEN.sha256").read_text("utf-8"):
        raise SystemExit("questions.yaml is not the frozen file")
    rows = yaml.safe_load(questions.read_text("utf-8"))
    return [r | {"lang": lang, "q": r[lang]} for r in rows for lang in ("en", "ar")]


# ------------------------------------------------------------------ did a quote get there?
def words(text: str) -> list[str]:
    text = re.sub(r"[\u064b-\u065f\u0640\u200e\u200f\u00ad]", "", text.translate(_DIGITS))
    text = re.sub("[أإآ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    # Quotes were copied from the text layer of the time, which held letters in a wrong order
    # ("ال تزيد" for "لا تزيد", "مويًا" for "يومًا"). The order inside an Arabic word therefore
    # does not count; numbers and the order of the words do. No quote is changed.
    text = re.sub("[\u0621-\u064a]+", lambda m: "".join(sorted(m[0])), text)
    return re.findall(r"\w+", text.lower())


def pairs(text: str) -> set[tuple[str, str]]:
    w = words(text)
    return set(zip(w, w[1:], strict=False))


def reached(quote: str, prompts: set[tuple[str, str]]) -> bool:
    """At least 70 % of the quote's word pairs: two programs read a page a little differently."""
    q = pairs(quote)
    return bool(q) and len(q & prompts) >= 0.7 * len(q)


# ------------------------------------------------------------------ the application
class Kept:
    """Scores and vectors on disk: a second check needs seconds."""

    def __init__(self, inner: Any, path: Path) -> None:
        self.inner, self.path, self.name = inner, path, inner.name
        self.dim = getattr(inner, "dim", 0)
        self.d: dict[bytes, Any] = pickle.loads(path.read_bytes()) if path.exists() else {}

    @staticmethod
    def key(*parts: str) -> bytes:
        return hashlib.sha1("\0".join(parts).encode()).digest()

    def _many(self, keys: list[bytes], make: Any) -> list[Any]:
        todo = [i for i, k in enumerate(keys) if k not in self.d]
        if todo:
            for i, v in zip(todo, make(todo), strict=True):
                self.d[keys[i]] = v
        return [self.d[k] for k in keys]

    def score(self, query: str, passages: Any) -> list[float]:
        ps = list(passages)
        keys = [self.key("s", query, p) for p in ps]
        return self._many(keys, lambda t: self.inner.score(query, [ps[i] for i in t]))

    def embed(self, texts: Any) -> list[list[float]]:
        ts = list(texts)
        return self._many([self.key("e", t) for t in ts], lambda t: self.inner.embed([ts[i] for i in t]))

    def count_tokens(self, text: str) -> int:
        return int(self.inner.count_tokens(text))

    def save(self) -> None:
        self.path.write_bytes(pickle.dumps(self.d))


class NoModel:
    """Keeps the prompts; answers nothing but the plan of the test."""

    model_label = "none"

    def __init__(self, count: Any) -> None:
        self.count, self.plan, self.prompts = count, None, []

    def count_tokens(self, text: str) -> int:
        return int(self.count(text))

    def complete(self, _s: Any, prompt: Any, values: dict[str, str], *_: Any, **__: Any) -> Any:
        from app.ingestion.enrich import EnrichResult

        self.prompts.append((prompt.name, values))
        text = None
        if prompt.name == "plan" and self.plan is not None:
            text = self.plan(values["titles"])
        elif prompt.name.startswith("answer_"):
            text = "x [1]"
        return EnrichResult(text, "ok" if text else "failed", None if text else "down")


def plan_of(x: dict[str, Any], titles: str) -> str:
    """The plan a perfect reader would make of the question, from the titles it is offered."""
    lines = titles.splitlines()
    at = {}
    for f in x["files"]:
        for line in lines:
            n, _, name = line.partition(". ")
            if f.rsplit(".", 1)[0] in name or name in f:
                at[f] = int(n)
    task = {"table": "calculate", "none": "fact"}.get(x["type"], x["type"])
    sides = [{"about": x["q"], "document": at.get(f, 0)} for f in x["files"]]
    return json.dumps({
        "task": task, "named": list(at.values()) if task != "compare" else [],
        "whole": task == "summary", "sides": sides if task == "compare" else [],
    })  # fmt: skip


def pipeline(llm: Any = None, cache: Path | None = None) -> tuple[Any, list[int]]:
    from app.core.settings import get_settings
    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    from app.retrieval.build import build_retriever, role_ids_for
    from app.services.storage import LocalStorage
    from sqlalchemy.orm import sessionmaker

    s = get_settings()
    r = build_retriever(s)
    if cache is not None:
        r.embedder = Kept(r.embedder, cache.with_suffix(".vec"))
        r.reranker = Kept(r.reranker, cache.with_suffix(".score")) if r.reranker else None
    session = sessionmaker(bind=get_engine(s), expire_on_commit=False)
    if llm == "none":
        llm = NoModel(r.embedder.count_tokens)
    pipe = QueryPipeline(s, r, session, LocalStorage(s.storage_root), **({"llm": llm} if llm else {}))
    return pipe, role_ids_for(s, ["chat_user"])


def check(plan: str, out: Path, part: str, minutes: float) -> None:
    of, parts = (int(n) for n in part.split("/"))
    pipe, roles = pipeline("none", out.with_name(f"{out.stem}.{of}.cache"))
    pipe.settings.answer_budget_seconds = 0
    todo = [x for x in items() if x["type"] not in ("library",)]
    done = {(r["id"], r["lang"]) for r in read(out)}
    start = time.time()
    with out.open("a", encoding="utf-8") as f:
        for x in todo[of::parts]:
            if (x["id"], x["lang"]) in done:
                continue
            if time.time() - start > minutes * 60:
                break
            llm = pipe.llm
            llm.prompts.clear()
            llm.plan = (lambda t, x=x: plan_of(x, t)) if plan == "truth" else None
            t: dict[str, float] = {}
            if hasattr(pipe, "_documents"):
                a = pipe._documents(x["q"], x["q"], x["lang"], roles, t, TASK[x["type"]])
            else:  # the version before Phase 37
                h = {"compare": pipe._compare, "summary": pipe._summary, "list": pipe._list,
                     "table": pipe._table_calc}.get(x["type"], pipe._fact)  # fmt: skip
                a = h(x["q"], x["q"], x["lang"], roles, t)
            sent = [v for n, v in llm.prompts if n.startswith("answer_")]
            tables = [v["schemas"] for n, v in llm.prompts if n == "sql"]
            seen = pairs(" ".join(v["sources"] for v in sent))
            got = [reached(p["quote"], seen) for p in x["points"]]
            row = {
                "id": x["id"], "lang": x["lang"], "type": x["type"], "route": a.route,
                "points": got, "files": sorted({s.file_name for s in a.sources}),
                "want": x["files"], "not_found": a.not_found, "calls": len(sent),
                "pages": sorted({(s.file_name, s.page or 0) for s in a.sources}),
                "two_pages": x.get("two_pages"),
                "table": any(f"from {w}" in s for s in tables for w in x["files"]),
                "s": round(sum(t.values()) / 1000, 1),
            }  # fmt: skip
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
    pipe.retriever.embedder.save()
    pipe.retriever.reranker.save()


def show_check(rows: list[dict[str, Any]]) -> None:
    print("passages with the answer that reached the prompt / questions with all of them")
    for kind in ("fact", "compare", "summary", "list", "table"):
        line = f"  {kind:8}"
        for lang in ("en", "ar"):
            mine = [r for r in rows if r["type"] == kind and r["lang"] == lang]
            pts = [p for r in mine for p in r["points"]]
            whole = sum(all(r["points"]) for r in mine)
            line += f"  {lang} {sum(pts):3}/{len(pts):3} {whole:2}/{len(mine):2}"
        print(line)
    for lang in ("en", "ar"):
        t = [r for r in rows if r["type"] == "table" and r["lang"] == lang]
        print(f"  right table offered {lang}: {sum(r['table'] for r in t)}/{len(t)}")


# ------------------------------------------------------------------ with the language model
def library_truth(key: str, roles: list[int]) -> dict[str, Any]:
    """Counted here from the database, not by the code under test."""
    from app.db.models import Document, DocumentRole, DocumentVersion
    from app.db.session import session_scope
    from sqlalchemy import select

    with session_scope() as s:
        rows = s.execute(
            select(Document.id, DocumentVersion.file_name, Document.created_at)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .join(DocumentRole, DocumentRole.document_id == Document.id)
            .where(DocumentVersion.is_latest, DocumentRole.role_id.in_(roles),
                   DocumentVersion.status.in_(["ready", "needs_review"]))
        ).all()  # fmt: skip
    files = {r[0]: r for r in rows}.values()
    names = [r[1] for r in files]
    this_month = time.strftime("%Y-%m", time.gmtime())
    test = {
        "count": lambda n: True,
        "excel": lambda n: n.endswith((".xlsx", ".xls")),
        "word": lambda n: n.endswith(".docx"),
        "labour": lambda n: "العمل" in n and "قانون" in n,
        "ntsb": lambda n: n.startswith(("MAR", "MIR")),
        "month": lambda n: True,
    }[key]
    if key == "month":
        names = [r[1] for r in files if r[2].strftime("%Y-%m") == this_month]
    return {"files": sorted(n for n in names if test(n)), "count": sum(map(test, names))}


def ask(out: Path, minutes: float, only: list[str]) -> None:
    pipe, roles = pipeline()
    done = {(r["id"], r["lang"]) for r in read(out)}
    every = items()
    # the kinds take turns, so a stopped run is still balanced
    turn: dict[str, int] = Counter()
    order = []
    for x in every:
        order.append((turn[x["type"]], KINDS.index(x["type"]), x))
        turn[x["type"]] += 1
    todo = [x for _, _, x in sorted(order, key=lambda o: o[:2])]
    if only:
        todo = [x for x in todo if x["id"] in only or x["type"] in only]
    here = set(library_truth("count", roles)["files"])
    if gone := [x for x in todo if not set(x["files"]) <= here]:
        print(f"not measured, their document is not here: {len(gone)}")
        todo = [x for x in todo if x not in gone]
    start = time.time()
    with out.open("a", encoding="utf-8") as f:
        for x in todo:
            if (x["id"], x["lang"]) in done:
                continue
            if time.time() - start > minutes * 60:
                break
            t0 = time.perf_counter()
            a = pipe.answer(x["q"], roles)
            if a.llm_error:
                raise SystemExit(f"the language model does not answer: {a.llm_error}")
            seen = pairs(" ".join(s.text for s in a.sources))
            row = {
                "id": x["id"], "lang": x["lang"], "type": x["type"], "q": x["q"], "text": a.text,
                "route": a.route, "not_found": a.not_found, "answer_state": a.answer_state,
                "choices": a.choices, "sql": a.sql,
                "cited": [[s.file_name, s.page or 0, s.page_to or 0] for s in a.sources if s.n in a.cited],
                "sources": sorted({s.file_name for s in a.sources}),
                "points": [reached(p["quote"], seen) for p in x["points"]],
                "want": x["files"], "s": round(time.perf_counter() - t0, 1),
                "timings_ms": {k: round(v) for k, v in a.timings_ms.items()},
            }  # fmt: skip
            if x["type"] == "library":
                row["truth"] = library_truth(x["truth"], roles)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(x["id"], x["lang"], row["s"], "s", flush=True)


def read(p: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []


#: A point counts as said when all its numbers are in the answer and its meaning is near a line.
NEAR = 0.6
#: Questions whose answer stands on a page that cannot be read, and that page.
UNREAD = {"p_scan2": 3}


def verdict(x: dict[str, Any], row: dict[str, Any], near: Any) -> str:
    """right | part | asked_back | not_found | wrong (automatic; the published run is also read by hand)."""
    if x["type"] == "none":
        if (page := UNREAD.get(x.get("id", ""))) and str(page) not in words(row["text"]):
            return "wrong"  # it must say that this page could not be read
        return "right" if row["not_found"] else "wrong"
    if x["type"] == "library":
        t = row["truth"]
        # only the first line: the items below it are numbered as well
        n = str(t["count"]) in words(row["text"].split("\n", 1)[0])
        listed = all(" ".join(words(f)) in " ".join(words(row["text"])) for f in t["files"])
        return "right" if n or (listed and t["files"]) else "wrong"
    if row["not_found"]:
        return "asked_back" if row.get("answer_state") == "missing_input" else "not_found"
    said = set(words(row["text"]))
    lines = [y for y in row["text"].splitlines() if y.strip()]
    ok = []
    for p in x["points"]:
        text = p[row["lang"]]
        numbers = {w for w in words(text) if w.isdigit()}
        ok.append(numbers <= said and max(near(text, lines), default=0.0) >= NEAR)
    if all(ok) or (x["type"] in ("list", "summary") and sum(ok) >= 0.7 * len(ok)):
        return "right"
    return "part" if any(ok) else "wrong"


def score(files: list[Path], out: Path | None) -> None:
    from app.core.settings import get_settings
    from app.retrieval.embeddings import build_embedder

    emb = build_embedder(get_settings())

    def near(text: str, lines: list[str]) -> list[float]:
        q, *rest = emb.embed([text, *lines])
        return [sum(a * b for a, b in zip(q, v, strict=True)) for v in rest]

    by = {(x["id"], x["lang"]): x for x in items()}
    rows = {(r["id"], r["lang"]): r for p in files for r in read(p)}
    table: dict[str, Counter[str]] = defaultdict(Counter)
    verdicts = []
    for k, r in rows.items():
        v = verdict(by[k], r, near)
        verdicts.append({"id": k[0], "lang": k[1], "type": r["type"], "verdict": v, "s": r["s"]})
        table[f"{r['type']} {k[1]}"][v] += 1
        table[f"all {k[1]}"][v] += 1
    for name in sorted(table):
        c = table[name]
        print(f"  {name:12} right {c['right']}/{sum(c.values())}  " + "  ".join(f"{k} {n}" for k, n in c.items() if k != "right"))
    print(f"  measured {len(rows)} of {len(by)}; "
          f"seconds per question: {sum(r['s'] for r in rows.values()) / max(1, len(rows)):.0f}")  # fmt: skip
    if out:  # numbers only: one file for each kind, in the form of the other tests
        out.mkdir(parents=True, exist_ok=True)
        for kind in ("", *KINDS):
            sel = [v for v in verdicts if not kind or v["type"] == kind]
            if not sel:
                continue
            data = [
                {"lang": v["lang"], "passed": v["verdict"] == "right", "seconds": v["s"],
                 "verdict": {"right": "right", "not_found": "asked", "asked_back": "asked"}.get(v["verdict"], "wrong")}
                for v in sel
            ]  # fmt: skip
            name = f"{SET}{'-' + kind if kind else ''}__p35.json"
            (out / name).write_text(json.dumps({"rows": data}), "utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("what", choices=["check", "show", "ask", "score"])
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--plan", default="truth", choices=["truth", "none"])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--part", default="0/1")
    ap.add_argument("--minutes", type=float, default=120)
    ap.add_argument("--only", nargs="*", default=[])
    ap.add_argument("--set", default=SET, help="folder of the questions in eval/")
    a = ap.parse_args()
    globals()["SET"] = a.set
    if a.what == "check":
        check(a.plan, a.out, a.part, a.minutes)
    elif a.what == "show":
        show_check([r for p in a.files for r in read(p)])
    elif a.what == "ask":
        ask(a.out, a.minutes, a.only)
    else:
        score(a.files, a.out)


if __name__ == "__main__":
    sys.exit(main())
