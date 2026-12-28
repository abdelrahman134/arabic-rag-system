"""Document search, one change at a time on the same questions (Phase 34, A3).

    python -m eval.phase34.retrieval words     # translation and one rewritten form (local LLM)
    python -m eval.phase34.retrieval score     # candidates and reranker scores (slow, resumable)
    python -m eval.phase34.retrieval report    # tables with 95 % intervals

``retrieval.ablation index`` must have built the copy of the collection with stem terms.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from eval import stats
from eval.phase34.doc_sets import holds, load_rows, questions
from eval.retrieval.ablation import STEMMED, fuse

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "eval/reports/phase34"
WORDS = OUT / "doc_words.jsonl"
SCORES = OUT / "doc_scores.jsonl"
DEPTH, TOP = 40, 6
MIN, SURE = 0.02, 0.22
REWRITE = (
    "Rewrite the question as the sentence of a company document that would answer it. Same "
    "language as the question, one line, no invented numbers or names: write X for the unknown "
    "value.\nQuestion: {q}\nSentence:"
)
BASE = ("dense_q", "bm25_q", "bm25_t")
CONFIGS: dict[str, tuple[tuple[str, ...], int]] = {
    "today": (BASE, 20),
    "40 candidates": (BASE, 40),
    "+ translated by meaning": ((*BASE, "dense_t"), 20),
    "+ rewritten form": ((*BASE, "dense_r", "bm25_r"), 20),
    "+ translated + rewritten": ((*BASE, "dense_t", "dense_r", "bm25_r"), 20),
    "+ Arabic stems": ((*BASE, "stem_q", "stem_t"), 20),
}


def key(x: dict[str, Any]) -> str:
    return f"{x['id']}:{x['lang']}:{x['i']}"


def words() -> None:
    import httpx
    from app.core.settings import get_settings
    from app.retrieval.build import build_translator

    s = get_settings()
    translate = build_translator(s)
    done = {r["key"] for r in load_rows(WORDS)}
    OUT.mkdir(parents=True, exist_ok=True)
    for x in questions():
        if key(x) in done:
            continue
        t = translate(x["q"], "en" if x["lang"] == "ar" else "ar")
        r = httpx.post(
            f"{str(s.llm.base_url).rstrip('/')}/chat/completions",
            json={"model": s.llm.model, "temperature": 0, "max_tokens": 80, "messages": [
                {"role": "user", "content": REWRITE.format(q=x["q"]) + " /no_think"}]},
            timeout=300,
        ).json()  # fmt: skip
        text = r["choices"][0]["message"]["content"].split("</think>")[-1].strip()
        if t is None:
            raise SystemExit("LLM unavailable; run again to continue")
        with WORDS.open("a", encoding="utf-8") as f:
            row = {"key": key(x), "t": t, "r": text.splitlines()[0] if text else ""}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def score(max_seconds: float) -> None:
    import time

    from app.core.settings import get_settings
    from app.ingestion.factory import _embedder
    from app.retrieval.build import role_ids_for
    from app.retrieval.index import DENSE, SPARSE, make_client
    from app.retrieval.rerank import LocalReranker
    from app.retrieval.search import _hit, permission_filter
    from app.retrieval.translation import check_translation
    from qdrant_client import models

    from eval.retrieval.stems import query_vector

    s = get_settings()
    c, emb, rr = make_client(s), _embedder(s), LocalReranker(s)
    flt = permission_filter(role_ids_for(s, ["chat_user"]), include_needs_review=False)
    w = {r["key"]: r for r in load_rows(WORDS)}
    done = {r["key"] for r in load_rows(SCORES)}
    start = time.time()
    for x in questions():
        if key(x) in done or key(x) not in w:
            continue
        if max_seconds and time.time() - start > max_seconds:
            break
        target = "en" if x["lang"] == "ar" else "ar"
        t, _ = check_translation(x["q"], w[key(x)]["t"], target, s.retrieval.glossary)
        sides = {k: v for k, v in (("q", x["q"]), ("t", t), ("r", w[key(x)]["r"])) if v}
        vecs = dict(zip(sides, emb.embed(list(sides.values())), strict=True))
        lists: dict[str, list[str]] = {}
        hits: dict[str, Any] = {}

        def run(name: str, coll: str, using: str, vec: Any, lists: Any = lists, hits: Any = hits) -> None:  # noqa: E501
            pts = c.query_points(
                coll, query=vec, using=using, query_filter=flt, limit=DEPTH, with_payload=True
            ).points
            lists[name] = [str(p.id) for p in pts]
            for p in pts:
                hits.setdefault(str(p.id), _hit(p))

        live = s.qdrant.collection_alias
        for side, text in sides.items():
            run(f"dense_{side}", live, DENSE, vecs[side])
            for stems, coll in ((False, live), (True, STEMMED)):
                i, v = query_vector(text, stems=stems)
                run(f"{'stem' if stems else 'bm25'}_{side}", coll, SPARSE,
                    models.SparseVector(indices=i, values=v))  # fmt: skip
        pool = sorted({i for names, n in CONFIGS.values() for i in fuse(lists, names)[:n]})
        q = dict(zip(pool, rr.score(x["q"], [hits[i].passage() for i in pool]), strict=True))
        again: dict[str, float] = {}
        if t and max(q.values(), default=0) < SURE:  # as in production: second reading
            head = sorted(pool, key=lambda i: -q[i])[:10]
            again = dict(zip(head, rr.score(t, [hits[i].passage() for i in head]), strict=True))
        row = {
            "key": key(x), "lists": lists, "q": q, "t": again,
            "hits": {i: [hits[i].file_name, hits[i].parent_id, holds(hits[i].text, x["contains"])]
                     for i in pool},
        }  # fmt: skip
        with SCORES.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def ranked(row: dict[str, Any], names: tuple[str, ...], n: int) -> list[tuple[float, str]]:
    pool = fuse(row["lists"], names)[:n]
    s = {i: row["q"][i] for i in pool}
    if max(s.values(), default=0) < SURE:
        s = {i: max(v, row["t"].get(i, 0.0)) for i, v in s.items()}
    return sorted(((v, i) for i, v in s.items()), reverse=True)


def stage(row: dict[str, Any], x: dict[str, Any], names: tuple[str, ...], n: int) -> str:
    """Where the right passage was lost (first place that explains it)."""
    good = {i for i, h in row["hits"].items() if h[2] and h[0] in x["files"]}
    order = ranked(row, names, n)
    inside = [k for k, (_, i) in enumerate(order) if i in good]
    if not inside:
        return "not in candidates"
    if inside[0] >= TOP:
        return "dropped by the reranker"
    return "found" if order[0][0] >= MIN else "dropped by the limit"


def report() -> None:
    from app.core.settings import get_settings
    from app.db.session import session_scope
    from sqlalchemy import text

    qs = {key(x): x for x in questions()}
    rows = {r["key"]: r for r in load_rows(SCORES)}
    with session_scope(get_settings()) as s:
        stored = s.execute(
            text("select v.file_name, c.id::text, c.version_id::text, c.text from chunks c join "
                 "document_versions v on v.id = c.version_id where v.is_latest and "
                 "c.parent_id is null order by c.version_id, c.ordinal")
        ).all()  # fmt: skip
    by_id = {i: n for n, (_, i, _, _) in enumerate(stored)}
    result: dict[str, Any] = {}
    for lang in ("en", "ar"):
        ans = [k for k in rows if qs[k]["lang"] == lang and qs[k]["contains"]]
        none = [k for k in rows if qs[k]["lang"] == lang and not qs[k]["contains"]]
        indexed = {
            k: any(f in qs[k]["files"] and holds(t, qs[k]["contains"]) for f, _, _, t in stored)
            for k in ans
        }
        base = {k: stage(rows[k], qs[k], *CONFIGS["today"]) == "found" for k in ans}
        res: dict[str, Any] = {
            "answerable": len(ans), "unanswerable": len(none),
            "failures": Counter(
                stage(rows[k], qs[k], *CONFIGS["today"]) if indexed[k] else "not indexed"
                for k in ans
            ),
        }  # fmt: skip
        for name, cfg in CONFIGS.items():
            ok = {k: stage(rows[k], qs[k], *cfg) == "found" for k in ans}
            through = [ranked(rows[k], *cfg)[0][0] >= MIN for k in none]
            res[name] = {
                "found": stats.interval([(qs[k]["id"], ok[k]) for k in ans]),
                "gained": sum(ok[k] and not base[k] for k in ans),
                "lost": sum(base[k] and not ok[k] for k in ans),
                "unanswerable reach the model": f"{sum(through)}/{len(none)}",
            }
        for limit in (0.02, 0.05, 0.1, 0.22):
            res[f"limit {limit}"] = {
                "answerable pass": sum(ranked(rows[k], *CONFIGS["today"])[0][0] >= limit for k in ans),
                "unanswerable pass": sum(
                    ranked(rows[k], *CONFIGS["today"])[0][0] >= limit for k in none
                ),
            }
        for width in (0, 1, 2):  # is the answer in the text the model would read?
            ok = {}
            for k in ans:
                order = ranked(rows[k], *CONFIGS["today"])[:TOP]
                parents = [rows[k]["hits"][i][1] or i for _, i in order]
                seen = [by_id[p] for p in parents if p in by_id]
                near = {seen[0] + d for d in range(-width, width + 1)} if seen else set()
                near = {n for n in near if 0 <= n < len(stored) and stored[n][2] == stored[seen[0]][2]}
                # as in SearchService._expand: a passage without a stored section is read itself
                alone = any(
                    h[2] and h[0] in qs[k]["files"] and (h[1] or i) not in by_id
                    for i, h in ((i, rows[k]["hits"][i]) for _, i in order)
                )
                ok[k] = alone or any(
                    stored[n][0] in qs[k]["files"] and holds(stored[n][3], qs[k]["contains"])
                    for n in {*seen, *near}
                )
            res[f"neighbours {width}"] = stats.interval([(qs[k]["id"], ok[k]) for k in ans])
        result[lang] = res
        print("\n##", lang)
        for a, b in res.items():
            print(f"{a:28}", json.dumps(b, ensure_ascii=False))
    (OUT / "doc_retrieval.json").write_text(json.dumps(result, indent=1), "utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["words", "score", "report"])
    ap.add_argument("--max-seconds", type=float, default=0)
    a = ap.parse_args()
    {"words": words, "score": lambda: score(a.max_seconds), "report": report}[a.step]()
