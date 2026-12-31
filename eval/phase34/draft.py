"""Draft the Phase 34 question sets with a hosted model (synthetic data only).

Another model writes the wordings, so the questions do not come from the author of the code.
Every reply is kept in ``drafts.jsonl``; a rerun only asks for what is missing.

    python -m eval.phase34.draft ssb|docs|unanswerable|followups|parts
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

HERE = Path(__file__).parent
CACHE = HERE / "drafts.jsonl"
MODEL = os.environ.get("DRAFT_MODEL", "openai/gpt-oss-120b")
STYLE = (
    "You write realistic questions that office users type into an assistant. Vary the wording "
    "strongly: formal, casual, short keyword style. Never add or drop a condition. Keep vessel "
    "names, codes and numbers exactly as given. In Arabic use natural Arabic (Modern Standard, "
    "Egyptian and Gulf wording mixed), keep Latin vessel names in Latin letters. Reply with JSON "
    "only."
)


def ask(key: str, prompt: str) -> dict[str, Any]:
    """One cached call."""
    done = {}
    if CACHE.exists():
        done = {r["key"]: r for r in map(json.loads, CACHE.read_text("utf-8").splitlines())}
    if key in done:
        return dict(done[key]["reply"])
    for wait in (5, 20, 60, 0):
        r = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ.get('LLM_API_KEY', '')}"},
            json={
                "model": MODEL,
                "temperature": 0.9,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": STYLE},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=120,
        )
        if r.status_code == 200:
            break
        if not wait or r.status_code not in (400, 429, 500, 503):
            raise SystemExit(f"stopped at {key}: HTTP {r.status_code} {r.text[:200]}")
        time.sleep(float(r.headers.get("retry-after", wait)))
    reply = json.loads(r.json()["choices"][0]["message"]["content"])
    with CACHE.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"key": key, "model": MODEL, "reply": reply}, ensure_ascii=False) + "\n")
    time.sleep(8)
    return dict(reply)


def ssb() -> None:
    """Three wordings per language for every meaning of ``ssb_heldout_plan.yaml``."""
    out = []
    for r in yaml.safe_load((HERE / "ssb_heldout_plan.yaml").read_text("utf-8")):
        a = ask(
            f"ssb:{r['id']}",
            f"A user of a ship-tracking database wants to know this: {r['desc']}\n"
            'Write 3 different questions in English and 3 in Arabic. {"en": [..3], "ar": [..3]}',
        )
        row = {"id": r["id"], "m": r["m"], "truth": r["truth"], "en": a["en"][:3], "ar": a["ar"][:3]}
        for lang in ("en", "ar"):
            for q in row[lang]:
                for v in r["m"].get("vessels", []):
                    if v.lower() not in q.lower():
                        print("name missing:", r["id"], lang, q)
        out.append(row)
    _write("ssb_heldout.yaml", out, "HELD OUT: never tune on these.")


def docs() -> None:
    """Two wordings per language for every fact."""
    facts = json.loads((HERE.parent / "corpus/manifest.json").read_text("utf-8"))["facts"]
    out = []
    rows = [json.loads(x) for x in CACHE.read_text("utf-8").splitlines()] if CACHE.exists() else []
    drafted = {r["key"] for r in rows}
    for i, (fid, contains) in enumerate(
        yaml.safe_load((HERE / "facts.yaml").read_text("utf-8")).items()
    ):
        if "--cached" in sys.argv and f"doc:{fid}" not in drafted:
            print("not drafted (daily limit of the free service):", fid)
            continue
        a = ask(
            f"doc:{fid}",
            f"This fact is written in a company document: {facts[fid]}\n"
            "Write 2 questions in English and 2 in Arabic that this fact answers. Name what the "
            "fact is about clearly enough that only this fact fits. Do not mention the answer, "
            'file formats, slides or the words in brackets. {"en": [..2], "ar": [..2]}',
        )
        out.append({"id": fid, "split": "heldout" if i % 2 else "dev", "contains": contains,
                    "en": a["en"][:2], "ar": a["ar"][:2]})  # fmt: skip
    _write("doc_questions.yaml", out, "split heldout: never tune on these.")


def unanswerable() -> None:
    """Questions about the same company that no document answers."""
    facts = json.loads((HERE.parent / "corpus/manifest.json").read_text("utf-8"))["facts"]
    known = "; ".join(re.sub(r"\(.*?\)", "", v).strip() for v in facts.values())
    out: list[dict[str, Any]] = []
    for part, kind in enumerate(
        (
            "a missing detail of a topic that IS in the list (same policy, project, contract or "
            "report, but a detail the list does not hold)",
            "an ordinary company topic that is NOT in the list at all",
            "a missing detail about a person, date, place, amount or reason behind a listed fact",
        )
    ):
        a = ask(
            f"none:{part}",
            f"Company documents hold exactly these facts:\n{known}\n\nWrite 20 questions employees "
            f"could ask that these facts do NOT answer, each about {kind}. Each question in "
            'English and the same question in Arabic. {"items": [{"en": "..", "ar": ".."}, ..20]}',
        )
        out += [{"id": f"u{part}{i:02d}", **x} for i, x in enumerate(a["items"])]
    _write("doc_unanswerable.yaml", out, "Nothing in the corpus answers these.")


def _write(name: str, rows: list[dict[str, Any]], note: str) -> None:
    head = (
        f"# {note} Wordings drafted by {MODEL}; Arabic not yet reviewed by a native speaker.\n"
    )
    body = "".join(
        "- " + json.dumps(r, ensure_ascii=False) + "\n" for r in rows
    )
    (HERE / name).write_text(head + body, encoding="utf-8")
    print(len(rows), name)


if __name__ == "__main__":
    globals()[sys.argv[1]]()
