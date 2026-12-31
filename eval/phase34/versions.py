"""Questions about the current and the replaced version of a document (Phase 34, A3).

    python -m eval.phase34.versions run --out FILE
    python -m eval.phase34.versions named --out FILE
    python -m eval.phase34.versions understand --out FILE

``run``: eight questions per language on the two versions of the leave policy. Too few for a
decision: they only show whether version questions work at all. Written before the first run.
``named``: the version is named by its number, mostly the current one.
``understand``: which version is meant, without answering; half of the questions only look as if
they were about an old version. Written before the first run, and none is in the example bank.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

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

NAMED = [
    ("current", "How many days of annual leave are given under v2 of the leave policy?",
     "كم يوماً مدة الإجازة السنوية في الإصدار 2 من سياسة الإجازات؟", ["30"]),
    ("current", "According to version 2 of the leave policy, how many leave days can be carried over?",
     "حسب النسخة الثانية من سياسة الإجازات، كم يوم ممكن أرحّل للسنة الجاية؟", ["15"]),
    ("current", "When did leave policy version 2 take effect?",
     "متى بدأ العمل بالإصدار الثاني من سياسة الإجازات؟", ["2026"]),
    ("earlier", "How many days of annual leave did v1 of the leave policy give?",
     "كم يوماً كانت الإجازة السنوية في الإصدار 1 من سياسة الإجازات؟", ["21"]),
]  # fmt: skip

#: expected version, English, Arabic
WHICH = [
    ("earlier", "What was the hotel limit in the old travel policy?",
     "كم كان حد الفندق في سياسة السفر القديمة؟"),
    ("earlier", "Before the last update, who had to approve purchases?",
     "قبل آخر تحديث، من كان يوافق على المشتريات؟"),
    ("earlier", "What did version 2 of the security policy say about passwords?",
     "ماذا قال الإصدار الثاني من سياسة الأمن عن كلمات المرور؟"),
    ("earlier", "How many remote work days were allowed under the replaced rules?",
     "كم يوم عمل عن بعد كان مسموحاً به في اللائحة الملغاة؟"),
    ("earlier", "Which training hours did the former training plan require?",
     "كم ساعة تدريب كانت الخطة السابقة تشترط؟"),
    ("all", "What is new in the updated purchasing policy compared with the one before?",
     "ما الجديد في سياسة المشتريات المحدّثة مقارنة بما قبلها؟"),
    ("all", "Did the password length change when the security policy was revised?",
     "هل تغيّر طول كلمة المرور عند مراجعة سياسة الأمن؟"),
    ("all", "Show me the differences between version 1 and version 2 of the travel policy.",
     "اعرض الفروق بين الإصدار الأول والثاني من سياسة السفر."),
    ("latest", "How do new employees get a building pass?",
     "كيف يحصل الموظفون الجدد على بطاقة الدخول؟"),
    ("latest", "What does the current travel policy say about flights?",
     "ماذا تقول سياسة السفر الحالية عن الرحلات الجوية؟"),
    ("latest", "How much revenue did the company make last year?",
     "كم كانت إيرادات الشركة في السنة الماضية؟"),
    ("latest", "Which old equipment must be returned to the IT department?",
     "ما الأجهزة القديمة التي يجب إعادتها إلى قسم تقنية المعلومات؟"),
    ("latest", "What previous experience does the job require?",
     "ما الخبرة السابقة المطلوبة للوظيفة؟"),
    ("latest", "How did sales change between 2024 and 2025?",
     "كيف تغيّرت المبيعات بين 2024 و2025؟"),
    ("latest", "How often must a password be changed?",
     "كل كم يوم يجب تغيير كلمة المرور؟"),
    ("latest", "What was decided in the previous meeting?",
     "ماذا تقرر في الاجتماع السابق؟"),
    # added after the first run, when examples of such look-alikes were added to the bank
    ("latest", "Where should the old laptops be stored?",
     "أين تُحفظ الحواسيب القديمة؟"),
    ("latest", "Who was the previous branch manager?",
     "من كان مدير الفرع السابق؟"),
    ("latest", "Did customer complaints go down between the first and the second quarter?",
     "هل انخفضت شكاوى العملاء بين الربع الأول والربع الثاني؟"),
    ("latest", "What were the results of the last fire drill?",
     "ما نتائج آخر تجربة إخلاء؟"),
    ("latest", "Can unused budget from the past year be spent?",
     "هل يمكن صرف الميزانية المتبقية من العام السابق؟"),
    ("latest", "How is a change of bank account reported?",
     "كيف يُبلَّغ عن تغيير الحساب البنكي؟"),
]  # fmt: skip


def pipeline() -> tuple[Any, list[int]]:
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
    return pipe, role_ids_for(s, ["chat_user"])


def understand(out: Path) -> None:
    pipe, roles = pipeline()
    done = {(r["lang"], r["i"]) for r in load_rows(out)}
    for i, (want, *texts) in enumerate(WHICH):
        for lang, q in zip(("en", "ar"), texts, strict=True):
            if (lang, i) in done:
                continue
            m = pipe.understanding().ask(q, lang, roles, []).meaning
            got = m.model_dump(exclude_defaults=True) if m else None
            right = m is not None and m.domain == "documents" and m.version == want
            row = {"lang": lang, "i": i, "q": q, "want": want, "right": right, "meaning": got}
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def run(out: Path, questions: list[Any] = QUESTIONS) -> None:
    pipe, roles = pipeline()
    done = {(r["lang"], r["i"]) for r in load_rows(out)}
    for i, (kind, en, ar, want) in enumerate(questions):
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
    ap.add_argument("step", choices=["run", "named", "understand"])
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    if a.step == "understand":
        understand(a.out)
    else:
        run(a.out, NAMED if a.step == "named" else QUESTIONS)
