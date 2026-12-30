"""Ask the questions of one part through the whole application and judge every answer.

    PYTHONPATH=<version>/backend:. python -m eval.phase35.run --split everyday --out FILE
    python -m eval.phase35.run --split everyday --out FILE --rescore      (no application)
    python -m eval.phase35.run --compare everyday BEFORE AFTER

``--fixture`` puts the invented ships in memory, with no documents: for an installation that
holds other data, which is neither read nor changed. ``--result`` writes verdicts only, no text.

Saved answers are kept, so a stopped run continues. ``--show`` prints the failures; it refuses
to do that for the held-out parts.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import yaml

from eval import stats
from eval.phase35 import score, truth
from eval.ssb.synthetic import run_eval, scoring

HERE = Path(__file__).parent
HELD = ("claude", "everyday", "hard", "none")
VERDICTS = ("right", "asked", "wrong")


def _yaml(p: Path) -> list[dict[str, Any]]:
    return list(yaml.safe_load(p.read_text("utf-8")) or [])


def items(split: str) -> list[dict[str, Any]]:
    """``{id, lang, i, q, t, part}`` for every question; ``t`` is the expected answer."""
    if split == "claude":
        out = []
        for i, line in enumerate(
            (HERE / "claude_questions.jsonl").read_text("utf-8").splitlines()
        ):
            r = json.loads(line)
            lang = r.get("language") or r.get("lang")
            key = str(r.get("pair") or r.get("id") or i).removesuffix(f"-{lang}")
            out.append({"id": key, "lang": lang, "i": 0, "q": r["question"], "part": r["part"],
                        "t": score.of_user(r)})  # fmt: skip
        return out
    if split in ("everyday", "hard"):
        rows = [
            r | {"t": truth.expected(r["query"])}
            for r in _yaml(HERE / f"heldout_{split}.yaml")
        ]
    elif split == "none":
        rows = [
            r | {"t": {"state": r["state"], "ship": r.get("ship")}, "part": r["state"]}
            for r in _yaml(HERE / "heldout_none.yaml")
        ]
    elif split == "dev35":  # the Phase 34b held-out set, which has been read
        rows = []
        for r in _yaml(HERE.parent / "phase34b" / "ssb_heldout2.yaml"):
            try:
                rows.append(r | {"t": truth.expected(r["truth"][1])})
            except truth.Bad:
                continue
    elif (
        HERE / f"{split}.yaml"
    ).exists():  # further development questions of this phase
        rows = [
            r | {"t": truth.expected(r["query"]) if "query" in r else {"state": r["state"], "ship": r.get("ship")}}
            for r in _yaml(HERE / f"{split}.yaml")
        ]  # fmt: skip
    else:
        return [
            {"id": x["id"], "lang": x["lang"], "i": x["i"], "q": x["q"], "old": x["truth"],
             "first": x.get("first"), "part": split}
            for x in run_eval.items(split)
        ]  # fmt: skip
    return [
        {
            "id": r["id"],
            "lang": lang,
            "i": i,
            "q": q,
            "t": r["t"],
            "part": r.get("part", split),
        }
        for i in range(max(len(r["en"]) for r in rows))
        for r in rows
        for lang in ("en", "ar")
        for q in r[lang][i : i + 1]
    ]


def judge(x: dict[str, Any], row: dict[str, Any]) -> tuple[str, list[str]]:
    lines = (row["text"] or "").splitlines()  # without the line on how new the data is
    lines = [y for y in lines if not y.startswith(("Data up to", "البيانات حتى"))]
    row = row | {"text": "\n".join(lines).strip()}
    if "t" in x:
        return score.verdict(x["t"], row)
    s = scoring.score(
        x["old"], row["text"], files=row["files"]
    )  # sets made before Phase 35
    if s["correct"]:
        return "right", []
    asked = str(row.get("answer_state") or "") in score.ASKED
    return ("asked" if asked else "wrong"), s["missing"]


def use_fixture(pipe: Any, store: Any) -> None:
    """Every table question is answered from ``store``; a document search finds nothing."""
    from types import SimpleNamespace

    from app.understanding import service

    service.open_store = lambda *_: nullcontext(store)
    service.ssb_role_ids = lambda _session, roles: roles
    pipe.retriever.search = lambda *_, **__: SimpleNamespace(hits=[])


def fixture_store() -> Any:
    from app.understanding.store import store_from_rows

    from eval.ssb.synthetic.generate import build

    names = {"fixes": "positions", "vessels": "tracked", "events": "events", "area_contacts": "contacts",
             "ais_contacts": "military", "sightings": "sightings", "screening": "screening"}  # fmt: skip
    rows = build()
    return store_from_rows({name: rows[k] for k, name in names.items()})


def ask(
    split: str, todo: list[dict[str, Any]], out: Path, max_seconds: float, fixture: bool = False
) -> None:
    from app.core.settings import get_settings
    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    from app.retrieval.build import build_retriever, role_ids_for
    from app.services.storage import LocalStorage
    from sqlalchemy.orm import sessionmaker

    done = {(r["id"], r["lang"], r["i"]) for r in read(out)}
    left = [x for x in todo if (x["id"], x["lang"], x["i"]) not in done]
    if not left:
        return
    s = get_settings()
    pipe = QueryPipeline(
        s, build_retriever(s), sessionmaker(bind=get_engine(s), expire_on_commit=False),
        LocalStorage(s.storage_root),
    )  # fmt: skip
    pipe.retriever.reranker = None
    roles = role_ids_for(s, ["chat_user"])
    held = fixture_store() if fixture else nullcontext()
    store = held.__enter__()  # open until the program ends
    if fixture:
        use_fixture(pipe, store)
    u = pipe.understanding()
    if split.startswith("dev"):  # the example bank may hold them: hide the asked group
        group = {x["q"]: x["id"] for x in todo}
        u.skip = group.get
    model = u.parser.complete

    calls: list[list[Any]] = []

    def must_answer(*a: Any) -> str:
        t0 = time.perf_counter()
        text = model(*a)
        calls.append([a[0].name, round((time.perf_counter() - t0) * 1000)])
        if text is None:
            raise SystemExit("LLM unavailable; run again to continue from here")
        return str(text)

    u.parser.complete = must_answer
    start = time.time()
    with out.open("a", encoding="utf-8") as f:
        for x in left:
            if max_seconds and time.time() - start > max_seconds:
                break
            hist = None
            if x.get("first"):
                hist = [
                    ("user", x["first"]),
                    ("assistant", pipe.answer(x["first"], roles).text),
                ]
            calls.clear()
            t0 = time.perf_counter()
            a = pipe.answer(x["q"], roles, history=hist)
            row = {k: x[k] for k in ("id", "lang", "i", "q")} | {
                "text": a.text,
                "answer_state": a.answer_state,
                "not_found": a.not_found,
                "files": [r.file_name for r in a.sources if r.n in a.cited],
                "ms": round((time.perf_counter() - t0) * 1000),
                "meaning": getattr(a, "meaning", None),
                "calls": list(calls),  # [prompt, milliseconds] of every model call
            }
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            f.flush()


def read(p: Path) -> list[dict[str, Any]]:
    return (
        [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []
    )


def judged(split: str, p: Path) -> dict[tuple[str, str, int], dict[str, Any]]:
    by = {(x["id"], x["lang"], x["i"]): x for x in items(split)}
    out = {}
    for r in read(p):
        k = (r["id"], r["lang"], r["i"])
        if k in by:
            v, missing = judge(by[k], r)
            out[k] = r | {"verdict": v, "missing": missing, "part": by[k]["part"]}
    return out


def table(rows: dict[tuple[str, str, int], dict[str, Any]], name: str) -> list[str]:
    out, right = [], {}
    for lang in ("en", "ar"):
        rs = [(k, r["verdict"]) for k, r in rows.items() if k[1] == lang]
        if not rs:
            continue
        cells = []
        for v in VERDICTS:
            a, lo, hi = stats.interval((k[0], x == v) for k, x in rs)
            cells.append(f"{v} {sum(x == v for _, x in rs)} = {100 * a:.1f} % ({100 * lo:.1f}-{100 * hi:.1f})")  # fmt: skip
            right[lang, v] = a
        out.append(f"{name} {lang} n={len(rs)}  " + "  ".join(cells))
    if ("ar", "right") in right and ("en", "right") in right:
        out.append(f"{name} gap in right answers {100 * (right['en', 'right'] - right['ar', 'right']):+.1f} points")  # fmt: skip
    return out


def compare(split: str, a: Path, b: Path) -> list[str]:
    before, after = judged(split, a), judged(split, b)
    out = []
    for lang in ("en", "ar"):
        for v in VERDICTS:
            x: dict[tuple[str, ...], float] = {}
            y: dict[tuple[str, ...], float] = {}
            for d, to in ((before, x), (after, y)):
                for (i, la, n_), r in d.items():
                    if la == lang:
                        to[i, la, str(n_)] = float(r["verdict"] == v)
            diff, lo, hi, n = stats.change(x, y)
            out.append(f"{split} {lang} {v}: {100 * diff:+.1f} points ({100 * lo:+.1f} to {100 * hi:+.1f}), n={n}")  # fmt: skip
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--split")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--rescore", action="store_true")
    ap.add_argument("--show", action="store_true", help="print the failures")
    ap.add_argument("--fixture", action="store_true")
    ap.add_argument("--result", type=Path)
    ap.add_argument("--only", help="ids and languages, such as E03-en,H05-ar")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--max-seconds", type=float, default=0)
    ap.add_argument("--compare", nargs=3, metavar=("SPLIT", "BEFORE", "AFTER"))
    a = ap.parse_args(argv)
    if a.compare:
        print("\n".join(compare(a.compare[0], Path(a.compare[1]), Path(a.compare[2]))))
        return 0
    only = set(a.only.split(",")) if a.only else None
    if not a.rescore:
        k, n = map(int, a.shard.split("/"))
        a.out.parent.mkdir(parents=True, exist_ok=True)
        todo = [x for x in items(a.split) if not only or f"{x['id']}-{x['lang']}" in only]
        ask(a.split, todo[k::n], a.out, a.max_seconds, a.fixture)
    rows = judged(a.split, a.out)
    if a.result:
        a.result.write_text(json.dumps({"complete": len(rows) == len(items(a.split)), "rows": [
            {"lang": r["lang"], "part": r["part"], "verdict": r["verdict"],
             "passed": r["verdict"] == "right", "seconds": r["ms"] / 1000}
            for r in rows.values()
        ]}), "utf-8")  # fmt: skip
    print("\n".join(table(rows, a.split)))
    parts = Counter(r["part"] for r in rows.values())
    if len(parts) > 1:
        for p in parts:
            print(
                "\n".join(table({k: r for k, r in rows.items() if r["part"] == p}, p))
            )
    if a.show:
        if a.split in HELD:
            raise SystemExit("held out: not shown")
        for r in rows.values():
            if r["verdict"] != "right":
                m = r.get("meaning") or {}
                print(r["id"], r["lang"], r["i"], r["verdict"], r["q"], "|", r["missing"][:2], "|",
                      json.dumps({k: v for k, v in m.items() if k != "understood"}, ensure_ascii=False))  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
