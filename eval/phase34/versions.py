"""Questions about the current and the replaced version of a document (Phase 34, A3).

    python -m eval.phase34.versions run --out FILE

Eight questions per language on the two versions of the leave policy. Too few for a decision:
they only show whether version questions work at all. Written before the first run.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from eval.phase34.doc_sets import holds, load_rows

#: kind, English, Arabic, expected strings
QUESTIONS = [
    ("current", "How many days of annual leave do employees get?",
     "كم يوماً مدة الإجازة السنوية للموظف؟", ["30"]),
    ("current", "How many annual leave days can be carried over to the next year?",
     "كم يوماً يمكن ترحيله من رصيد الإجازة السنوية إلى السنة التالية؟", ["15"]),
    ("current", "When did the current leave policy take effect?",
     "متى بدأ العمل بسياسة الإجازات الحالية؟", ["2026"]),
    ("earlier", "How many days of annual leave did the previous leave policy give?",
     "كم يوماً كانت الإجازة السنوية في سياسة الإجازات السابقة؟", ["21"]),
    ("earlier", "In version 1 of the leave policy, how many days could be carried over?",
     "في الإصدار الأول من سياسة الإجازات، كم يوماً كان يجوز ترحيله؟", ["10"]),
    ("earlier", "When did the old leave policy take effect?",
     "متى بدأ العمل بسياسة الإجازات القديمة؟", ["2024"]),
    ("change", "What changed in annual leave between the old and the new leave policy?",
     "ما الذي تغيّر في مدة الإجازة السنوية بين سياسة الإجازات القديمة والجديدة؟", ["21", "30"]),
    ("change", "How did the carry-over limit change between the two versions of the leave policy?",
     "كيف تغيّر حد ترحيل الإجازة بين إصداري سياسة الإجازات؟", ["10", "15"]),
]  # fmt: skip


def run(out: Path) -> None:
    from app.core.settings import get_settings
    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    from app.retrieval.build import build_retriever, role_ids_for
    from app.services.storage import LocalStorage
    from sqlalchemy.orm import sessionmaker

    s = get_settings()
    pipe = QueryPipeline(
        s, build_retriever(s), sessionmaker(bind=get_engine(s), expire_on_commit=False),
        LocalStorage(s.storage_root),
    )  # fmt: skip
    roles = role_ids_for(s, ["chat_user"])
    done = {(r["lang"], r["i"]) for r in load_rows(out)}
    for i, (kind, en, ar, want) in enumerate(QUESTIONS):
        for lang, q in (("en", en), ("ar", ar)):
            if (lang, i) in done:
                continue
            t0 = time.perf_counter()
            a = pipe.answer(q, roles)
            if a.llm_error:
                raise SystemExit(f"LLM unavailable ({a.llm_error}); run again to continue")
            row = {"lang": lang, "i": i, "kind": kind, "q": q, "want": want,
                   "right": not a.not_found and holds(a.text, want), "text": a.text,
                   "route": a.route, "meaning": a.meaning, "s": round(time.perf_counter() - t0, 1)}  # fmt: skip
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["run"])
    ap.add_argument("--out", type=Path, required=True)
    run(ap.parse_args().out)
