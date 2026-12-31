"""Retrieval ablations on paired Arabic/English questions (Phase 33, phase 3).

Every manifest fact is asked in both languages, so the Arabic-English gap is a paired
comparison. Facts are split into dev/heldout by a hash of the fact key.

Steps (each one resumable, nothing uses a hosted service):

    python -m eval.retrieval.ablation translate  # query translations, configured LLM
    python -m eval.retrieval.ablation index      # copy of the live collection + stem terms
    python -m eval.retrieval.ablation score      # candidates and reranker scores (slow)
    python -m eval.retrieval.ablation report --split dev
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval" / "phase37"))

from build_document_sets import (  # noqa: E402
    AR_QUESTIONS,
    EN_TEMPLATES,
    RESTRICTED,
    RESTRICTED2,
    RESTRICTED3,
    TOPICS,
    files_for,
    numbers,
)

OUT = ROOT / "eval" / "reports" / "phase33"
CACHE = ROOT / "data" / "cache" / "phase33_retrieval"
STEMMED = "phase33_stems"
DEPTH = 40


#: Asked like the others, but nothing in the corpus answers them (English, Arabic).
UNANSWERABLE = (
    ("How many parking spaces does the Dammam office have?", "كم عدد مواقف السيارات في مكتب الدمام؟"),
    ("What is the dress code for customer visits?", "ما قواعد اللباس عند زيارة العملاء؟"),
    ("Which bank handles the payroll transfers?", "أي بنك يتولى تحويل الرواتب؟"),
    ("What is the warranty period of the office printers?", "ما مدة ضمان طابعات المكاتب؟"),
    ("Which courier company delivers the mail?", "أي شركة شحن توصل البريد؟"),
    ("How much is the gym membership subsidy?", "كم قيمة دعم الاشتراك في النادي الرياضي؟"),
    ("When does the canteen close?", "متى يغلق مطعم الموظفين؟"),
    ("What fines apply for late invoices from customers?", "ما غرامة تأخر العملاء في سداد الفواتير؟"),
    ("How many drones does the company own?", "كم طائرة مسيّرة تملك الشركة؟"),
    ("What is the referral bonus for new hires?", "ما مكافأة ترشيح موظف جديد؟"),
    ("What is the share price of the company?", "كم سعر سهم الشركة؟"),
    ("Which hotel is used for visitors in Muscat?", "ما الفندق المعتمد للزوار في مسقط؟"),
)


def questions() -> list[dict[str, Any]]:
    """One row per fact and language; restricted files are left out."""
    facts = json.loads((ROOT / "eval/corpus/manifest.json").read_text(encoding="utf-8"))["facts"]
    out = []
    for key, value in facts.items():
        files = files_for(key)
        if key not in TOPICS or not files:
            continue
        # A restricted fact must be "not found" for this user.
        hidden = files[0] in (RESTRICTED, RESTRICTED2, RESTRICTED3)
        split = "dev" if zlib.crc32(key.encode()) % 2 else "heldout"
        for lang, q in (
            ("en", EN_TEMPLATES[0].format(topic=TOPICS[key])),
            ("ar", AR_QUESTIONS[key]),
        ):
            out.append(
                {
                    "id": f"{key}:{lang}",
                    "key": key,
                    "lang": lang,
                    "q": q,
                    "split": split,
                    "file": None if hidden else files[0].split("/")[-1],
                    "numbers": numbers(value),
                }
            )
    for i, pair in enumerate(UNANSWERABLE):
        for lang, q in zip(("en", "ar"), pair, strict=True):
            out.append(
                {
                    "id": f"none{i}:{lang}", "key": f"none{i}", "lang": lang, "q": q,
                    "split": "dev" if i % 2 else "heldout", "file": None, "numbers": [],
                }
            )  # fmt: skip
    return out


def _json(name: str) -> dict[str, Any]:
    p = CACHE / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save(name: str, data: Any) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def chosen(split: str, every: int) -> list[dict[str, Any]]:
    """Every n-th answerable fact per split, and every unanswerable one (there are few)."""
    out = []
    for part in ("dev", "heldout"):
        mine = [x for x in questions() if x["split"] == part and split in ("all", part)]
        keys = list(dict.fromkeys(x["key"] for x in mine if x["file"]))
        keep = set(keys[::every]) | {x["key"] for x in mine if x["file"] is None}
        out += [x for x in mine if x["key"] in keep]
    return out


def translate(split: str, every: int) -> None:
    from app.core.settings import get_settings
    from app.retrieval.build import build_translator

    tr, done = build_translator(get_settings()), _json("translations.json")
    for x in chosen(split, every):
        if x["id"] not in done:
            t = tr(x["q"], "en" if x["lang"] == "ar" else "ar")
            if t is None:
                print("LLM unavailable, stopping", file=sys.stderr)
                return
            done[x["id"]] = t
            _save("translations.json", done)
    print(len(done), "translations")


def index() -> None:
    """Same points, dense vectors and payload; sparse vectors with the stem terms added."""
    from qdrant_client import models

    from app.core.settings import get_settings
    from app.retrieval.index import DENSE, SPARSE, QdrantIndex, make_client
    from eval.retrieval.stems import document_vector

    s = get_settings()
    c = make_client(s)
    if c.collection_exists(STEMMED):
        c.delete_collection(STEMMED)  # this script's own copy
    dim = c.get_collection(s.qdrant.collection_alias).config.params.vectors[DENSE].size
    QdrantIndex(c, STEMMED + "_alias", STEMMED, dim).ensure()
    offset, n = None, 0
    while True:
        pts, offset = c.scroll(
            s.qdrant.collection_alias,
            limit=256,
            offset=offset,
            with_payload=True,
            with_vectors=True,
        )
        new = []
        for p in pts:
            pl = p.payload
            text = "\n".join(x for x in (pl.get("context_header"), pl.get("text")) if x)
            idx, vals = document_vector(text, s.qdrant.bm25_avg_len, stems=True)
            new.append(
                models.PointStruct(
                    id=p.id,
                    payload=pl,
                    vector={
                        DENSE: p.vector[DENSE],
                        SPARSE: models.SparseVector(indices=idx, values=vals),
                    },
                )
            )
        c.upsert(STEMMED, new, wait=True)
        n += len(new)
        if offset is None:
            break
    print(n, "points")


# lists fetched per question: (query side, field) -> ranked chunk ids
def score(max_seconds: float, split: str, every: int = 1, current: bool = False) -> None:
    from qdrant_client import models

    from app.core.settings import get_settings
    from app.ingestion.factory import _embedder
    from app.retrieval.build import role_ids_for
    from app.retrieval.index import DENSE, SPARSE, make_client
    from app.retrieval.rerank import LocalReranker
    from app.retrieval.search import _hit, permission_filter
    from eval.retrieval.stems import query_vector

    s = get_settings()
    c, emb, rr = make_client(s), _embedder(s), LocalReranker(s)
    flt = permission_filter(role_ids_for(s, ["chat_user"]), include_needs_review=False)
    tr, start = _json("translations.json"), time.time()
    path = CACHE / "scores.jsonl"
    CACHE.mkdir(parents=True, exist_ok=True)
    done = {json.loads(x)["id"] for x in path.read_text().splitlines()} if path.exists() else set()
    todo = [x for x in chosen(split, every) if x["id"] not in done]
    with path.open("a", encoding="utf-8") as f:
        for x in todo:
            if max_seconds and time.time() - start > max_seconds:
                break
            sides = {"q": x["q"]} | ({"t": tr[x["id"]]} if x["id"] in tr else {})
            lists: dict[str, list[str]] = {}
            hits: dict[str, Any] = {}

            def run(
                name: str, coll: str, using: str, vec: Any, lists: Any = lists, hits: Any = hits
            ) -> None:
                res = c.query_points(
                    coll, query=vec, using=using, query_filter=flt, limit=DEPTH, with_payload=True
                ).points
                lists[name] = [str(p.id) for p in res]
                for p in res:
                    hits.setdefault(str(p.id), _hit(p))

            for side, text in sides.items():
                run(f"dense_{side}", s.qdrant.collection_alias, DENSE, emb.embed([text])[0])
                for stems, coll in ((False, s.qdrant.collection_alias), (True, STEMMED)):
                    i, v = query_vector(text, stems=stems)
                    run(
                        f"{'stem' if stems else 'bm25'}_{side}",
                        coll,
                        SPARSE,
                        models.SparseVector(indices=i, values=v),
                    )
            # the reranker only sees what some configuration can send it
            names, depth = ([BASE], 20) if current else (list(CONFIGS.values()), DEPTH)
            pool = sorted({cid for n in names for cid in fuse(lists, n)[:depth]})
            scores = {
                side: dict(
                    zip(pool, rr.score(text, [hits[i].passage() for i in pool]), strict=True)
                )
                for side, text in sides.items()
            }
            f.write(
                json.dumps(
                    {
                        "id": x["id"],
                        "lists": lists,
                        "scores": scores,
                        "hits": {
                            i: [hits[i].file_name, hits[i].language, _has(x, hits[i].text)]
                            for i in pool
                        },
                    }
                )
                + "\n"
            )
            f.flush()


def _has(x: dict[str, Any], text: str) -> bool:
    return bool(x["numbers"]) and set(x["numbers"]) <= set(numbers(text.translate(_DIGITS)))


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")

BASE = ("dense_q", "bm25_q", "bm25_t")
CONFIGS: dict[str, tuple[str, ...]] = {
    "today": BASE,
    "+dense translated": (*BASE, "dense_t"),
    "+stems": ("dense_q", "stem_q", "stem_t"),
    "+both": ("dense_q", "dense_t", "stem_q", "stem_t"),
}


def fuse(lists: dict[str, list[str]], names: tuple[str, ...], k: int = 60) -> list[str]:
    """Reciprocal rank fusion of the lists that exist."""
    total: dict[str, float] = {}
    for n in names:
        for r, cid in enumerate(lists.get(n, [])):
            total[cid] = total.get(cid, 0.0) + 1 / (k + r + 1)
    return sorted(total, key=lambda i: -total[i])


def rank(
    row: dict[str, Any], x: dict[str, Any], names: tuple[str, ...], n: int, how: str
) -> list[tuple[float, str]]:
    """Reranked candidates: ``question`` | ``own`` (passage's language) | ``max``."""
    q, t = row["scores"]["q"], row["scores"].get("t", {})
    out = []
    for cid in fuse(row["lists"], names)[:n]:
        same = row["hits"][cid][1] in (x["lang"], None)
        s = q[cid]
        if how == "max":
            s = max(s, t.get(cid, 0.0))
        elif how == "own" and not same:
            s = t.get(cid, s)
        out.append((s, cid))
    return sorted(out, key=lambda p: -p[0])


def report(split: str) -> None:
    qs = {x["id"]: x for x in questions() if split in ("all", x["split"])}
    rows = [json.loads(x) for x in (CACHE / "scores.jsonl").read_text().splitlines()]
    rows = [r for r in rows if r["id"] in qs]
    both = {qs[r["id"]]["key"] for r in rows if r["id"].endswith(":en")} & {
        qs[r["id"]]["key"] for r in rows if r["id"].endswith(":ar")
    }
    rows = [r for r in rows if qs[r["id"]]["key"] in both]
    gates(rows, qs, split)
    rows = [r for r in rows if qs[r["id"]]["file"]]
    table = []
    for name, lists in CONFIGS.items():
        for n in (20, 40):
            for how in ("question", "own", "max"):
                rec: dict[str, Any] = {"config": name, "candidates": n, "rerank": how}
                for lang in ("en", "ar"):
                    mine = [r for r in rows if qs[r["id"]]["lang"] == lang]
                    found = top6 = fact = fact_n = passed = rescued = 0
                    for r in mine:
                        x = qs[r["id"]]
                        order = rank(r, x, lists, n, how)
                        good = [i for i, (_, c) in enumerate(order) if r["hits"][c][0].startswith(x["file"])]
                        found += bool(good)
                        top6 += bool(good) and good[0] < 6
                        if x["numbers"] and any(h[2] for h in r["hits"].values()):
                            fact_n += 1
                            fact += any(
                                r["hits"][c][2] and r["hits"][c][0].startswith(x["file"])
                                for _, c in order[:6]
                            )
                        best = order[0][0] if order else 0.0
                        passed += best >= 0.22 and bool(good) and good[0] < 6
                        rescued += best < 0.22
                    m = max(1, len(mine))
                    rec[lang] = {
                        "n": len(mine),
                        "recall_before": round(found / m, 3),
                        "recall@6": round(top6 / m, 3),
                        "fact@6": round(fact / max(1, fact_n), 3),
                        "recall@6_after_gate": round(passed / m, 3),
                        "gate_not_found": round(rescued / m, 3),
                    }
                table.append(rec)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"retrieval_ablation_{split}.json").write_text(json.dumps(table, indent=1) + "\n")
    print(
        f"{'config':20}{'n':>4} {'rerank':9}"
        + "".join(f"| {lg} before @6  fact  gated notfound " for lg in ("en", "ar"))
    )
    for r in table:
        print(
            f"{r['config']:20}{r['candidates']:>4} {r['rerank']:9}"
            + "".join(
                "|    {recall_before:.2f}  {recall@6:.2f}  {fact@6:.2f}  {recall@6_after_gate:.2f}  "
                "{gate_not_found:.2f}    ".format(**r[lg])
                for lg in ("en", "ar")
            )
        )
    print(table[0]["en"]["n"], "facts per language")


def gates(rows: list[dict[str, Any]], qs: dict[str, Any], split: str) -> None:
    """Best score of answerable and unanswerable questions per language pair and threshold."""
    out: dict[str, Any] = {}
    for how in ("question", "own", "max"):
        for lang in ("en", "ar"):
            for cross in (False, True):
                yes, no = [], []
                for r in rows:
                    x = qs[r["id"]]
                    if x["lang"] != lang:
                        continue
                    order = rank(r, x, BASE, 20, how)
                    if not order or (r["hits"][order[0][1]][1] not in (lang, None)) != cross:
                        continue
                    right = any(x["file"] and r["hits"][c][0].startswith(x["file"]) for _, c in order[:6])
                    if x["file"] is None:
                        no.append(order[0][0])
                    elif right:
                        yes.append(order[0][0])
                name = f"{how}: {lang} question, {'other' if cross else 'same'} language on top"
                out[name] = {
                    "answerable": len(yes),
                    "unanswerable": len(no),
                    "kept/refused at": {
                        str(g): [sum(s >= g for s in yes), sum(s < g for s in no)]
                        for g in (0.02, 0.05, 0.1, 0.15, 0.22, 0.3, 0.4, 0.5)
                    },
                }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"retrieval_gates_{split}.json").write_text(json.dumps(out, indent=1) + "\n")
    for name, g in out.items():
        print(f"{name:52}{g['answerable']:3} yes {g['unanswerable']:3} no  {g['kept/refused at']}")


def accepted(
    r: dict[str, Any], x: dict[str, Any], how: str, same: float, other: float
) -> list[str]:
    """The passages the search really returns: gate, rescue and cross-lingual floor included."""
    order = rank(r, x, BASE, 20, how)
    if not order:
        return []
    agreed: set[str] = set()
    # The second look at the translated question starts below 0.22, whatever the gate is.
    if how == "question" and order[0][0] < max(same, 0.22) and "t" in r["scores"]:
        t = r["scores"]["t"]
        head = [c for _, c in order[:10]]
        q = {c: v for v, c in order}
        q.update({c: max(q[c], t.get(c, 0.0)) for c in head})
        agreed = set(sorted(head, key=lambda c: -t.get(c, 0.0))[:3])
        order = sorted(((v, c) for c, v in q.items()), key=lambda p: -p[0])
    best, top = order[0]
    cross = r["hits"][top][1] not in (x["lang"], None)
    ok = best >= same or (cross and best >= other and (how != "question" or top in agreed))
    return [c for v, c in order if v >= 0.01][:6] if ok else []


def rules(split: str) -> None:
    """Evidence found and unanswerable questions refused, by acceptance rule and language."""
    qs = {x["id"]: x for x in questions() if split in ("all", x["split"])}
    rows = [json.loads(x) for x in (CACHE / "scores.jsonl").read_text().splitlines()]
    rows = [r for r in rows if r["id"] in qs]
    out = []
    for how in ("question", "own", "max"):
        for same in (0.22, 0.1, 0.05, 0.02, 0.01):
            for other in (0.05, 0.02, 0.01):
                rec: dict[str, Any] = {"rerank": how, "gate": same, "cross_floor": other}
                for lang in ("en", "ar"):
                    c = {"found": 0, "of": 0, "false_not_found": 0, "refused": 0, "no_answer": 0}
                    for r in rows:
                        x = qs[r["id"]]
                        if x["lang"] != lang:
                            continue
                        got = accepted(r, x, how, same, other)
                        if x["file"] is None:
                            c["no_answer"] += 1
                            c["refused"] += not got
                        else:
                            c["of"] += 1
                            c["false_not_found"] += not got
                            c["found"] += any(r["hits"][i][0].startswith(x["file"]) for i in got)
                    rec[lang] = c
                out.append(rec)
                print(
                    f"{how:9} gate {same:<5} cross {other:<5}"
                    + "".join(
                        f" | {lg} found {c['found']}/{c['of']}, empty {c['false_not_found']}, "
                        f"refused {c['refused']}/{c['no_answer']}"
                        for lg in ("en", "ar")
                        for c in [rec[lg]]
                    )
                )
    (OUT / f"retrieval_rules_{split}.json").write_text(json.dumps(out, indent=1) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("step", choices=["translate", "index", "score", "report"])
    ap.add_argument("--split", default="dev", choices=["dev", "heldout", "all"])
    ap.add_argument("--max-seconds", type=float, default=0)
    ap.add_argument("--every", type=int, default=1, help="keep every n-th fact (both languages)")
    ap.add_argument("--current", action="store_true", help="only the current search (faster)")
    a = ap.parse_args()
    if a.step == "score":
        score(a.max_seconds, a.split, a.every, a.current)
    elif a.step == "report":
        if not a.current:
            report(a.split)
        rules(a.split)
    elif a.step == "translate":
        translate(a.split, a.every)
    else:
        index()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
