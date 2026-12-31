"""The Phase 34 document questions: 69 facts, two wordings per language, and questions that the
corpus does not answer.

Drafted questions that the corpus does answer (also partly), and wordings that ask for something
else than the expected text, are left out below, each with the reason. This was decided before the
first run; no wording was changed. Eight facts have no wordings: the free service allowed no more.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).parent
LEAVE = ["leave_policy_v1.docx", "leave_policy_v2.docx"]
ANSWERED = {
    "u001": "false premise: 75 %, not 50 %", "u002": "leave requests: 14 days' notice",
    "u003": "the policy says at most two days", "u006": "both versions state their own limit",
    "u007": "digits and symbols are stated", "u008": "the IT Service Desk unlocks",
    "u010": "BitLocker", "u011": "three quotes in this band", "u014": "only Grade A",
    "u018": "a recovery plan is stated", "u201": "the IT Service Desk unlocks",
    "u205": "Q4", "u206": "manager's approval is stated", "u208": "the partner is named",
    "u212": "the Security Desk extension", "u214": "the direct manager follows them",
}  # fmt: skip

#: (fact, wording or None for all) -> reason
MISFIT = {
    ("leave.sick", None): "asks for the pay rate, the expected text is the number of days",
    ("min.attendees", None): "names meetings that never took place",
    ("travel.business_class", None): "asks for the grade, the expected text is the hours",
    ("strat.vision", None): "the expected year is in the question",
    ("txt.helpdesk", None): "asks for a file, the expected text is in the question",
    ("audit.findings", None): "each wording asks for one of the two expected numbers",
    ("itsec.lockout", 0): "the expected number is in the question",
    ("itsec.incident_hours", 1): "asks to whom",
    ("memo.relocation", 0): "asks when, the expected text is in the question",
    ("itr.uptime", 1): "the expected number is in the question",
    ("img.receipt_total", 1): "the expected number is in the question",
    ("img.sprint", 1): "asks for the sprint",
    ("legacy_pdf.summer_hours", 1): "asks for one of the two times",
}


def files_of(fact: str) -> list[str]:
    """Names of the files that state a fact."""
    import sys

    sys.path.insert(0, str(HERE.parent / "phase37"))
    from build_document_sets import files_for

    names = [f.split("/")[-1] for f in files_for(fact)]
    # "leave_policy" means both versions; no stored file has that name
    return [n for f in names for n in (LEAVE if f == "leave_policy" else [f])]


def questions(wordings: int = 2) -> list[dict[str, Any]]:
    """Flat list; ``contains`` holds alternatives separated by ``|``."""
    from eval.retrieval.ablation import UNANSWERABLE

    out = []
    for r in yaml.safe_load((HERE / "doc_questions.yaml").read_text("utf-8")):
        for i in range(wordings):
            if (r["id"], None) in MISFIT or (r["id"], i) in MISFIT:
                continue
            for lang in ("en", "ar"):
                out.append(
                    {"id": r["id"], "lang": lang, "i": i, "q": r[lang][i], "split": r["split"],
                     "contains": r["contains"], "files": files_of(r["id"])}
                )  # fmt: skip
    none = [
        (r["id"], r["en"], r["ar"])
        for r in yaml.safe_load((HERE / "doc_unanswerable.yaml").read_text("utf-8"))
        if r["id"] not in ANSWERED
    ] + [(f"n{i:02d}", en, ar) for i, (en, ar) in enumerate(UNANSWERABLE)]
    for k, (uid, en, ar) in enumerate(none):
        for lang, q in (("en", en), ("ar", ar)):
            out.append(
                {"id": uid, "lang": lang, "i": 0, "q": q, "split": "heldout" if k % 2 else "dev",
                 "contains": [], "files": []}
            )  # fmt: skip
    return out


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def holds(text: str, contains: list[str]) -> bool:
    """Every expected string (one of its alternatives) is in the text, as a whole number."""
    import re

    t = text.translate(_DIGITS).lower()

    def one(a: str) -> bool:
        a = a.lower().strip()
        if a[:1].isdigit():
            return re.search(rf"(?<![\d.,]){re.escape(a)}(?![\d]|[.,]\d)", t) is not None
        return a in t

    return bool(contains) and all(any(one(a) for a in c.split("|")) for c in contains)


def load_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()] if path.exists() else []
