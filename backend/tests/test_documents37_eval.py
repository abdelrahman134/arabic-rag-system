"""The scorer of the Phase 37 document questions."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from eval.documents37 import run


def _near(text: str, lines: list[str]) -> list[float]:
    a = set(run.words(text))
    return [len(a & set(run.words(x))) / len(a) for x in lines]


A, B = "Maternity leave is 90 days [1].", "Maternity leave is 120 days [2]."
POINTS = [
    {"en": "maternity leave is 90 days", "ar": "إجازة الوضع 90 يومًا", "file": "a.pdf"},
    {"en": "maternity leave is 120 days", "ar": "إجازة الوضع 120 يومًا", "file": "b.pdf"},
]


@pytest.mark.parametrize(
    ("kind", "text", "not_found", "want"),
    [
        ("compare", f"{A}\n{B}", False, "right"),
        ("compare", "Maternity leave is 90 days [1].", False, "part"),
        ("compare", "Maternity leave is 60 days [1].", False, "wrong"),
        ("compare", "Not found.", True, "not_found"),
        ("none", "Not found.", True, "right"),
        ("none", "It is 5 days [1].", False, "wrong"),
    ],
)  # fmt: skip
def test_verdicts(kind: str, text: str, not_found: bool, want: str) -> None:
    x = {"type": kind, "points": POINTS if kind != "none" else []}
    row = {"lang": "en", "text": text, "not_found": not_found}
    assert run.verdict(x, row, _near) == want


def test_a_quote_is_found_across_line_breaks_and_not_in_other_text() -> None:
    quote = "the captain did not check the weather radar before departure"
    page = run.pairs(
        "... the captain did not\ncheck the weather radar before depar-\nture and left"
    )
    assert run.reached(quote, page)
    assert not run.reached(quote, run.pairs("the captain checked the radar before the departure"))


def test_the_perfect_plan_names_the_titles_of_the_question() -> None:
    titles = "1. Law 2003 (law2003.pdf)\n2. Leave Policy (leave.docx)\n3. law2025"
    x: dict[str, Any] = {"type": "compare", "q": "q", "files": ["law2003.pdf", "law2025.pdf"]}
    plan = json.loads(run.plan_of(x, titles))
    assert [s["document"] for s in plan["sides"]] == [1, 3] and plan["named"] == []
    x |= {"type": "list", "files": ["leave.docx"]}
    assert json.loads(run.plan_of(x, titles))["named"] == [2]


def test_a_numbered_list_does_not_give_the_count_away() -> None:
    from eval.documents37.run import verdict

    x = {"type": "library"}
    truth = {"files": ["a.xlsx"] * 4, "count": 4}
    row = {"text": "7 documents:\n\n1. b\n2. c\n3. d\n4. e", "truth": truth, "not_found": False}
    assert verdict(x, row, None) == "wrong"
    assert verdict(x, row | {"text": "4 documents:\n1. b"}, None) == "right"


def test_the_pack_of_phase_38_uses_the_same_program(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run, "SET", "docpack38")
    items = run.items()
    assert len(items) == 94
    assert {x["type"] for x in items} <= set(run.KINDS) & set(run.TASK)
    unread = {"type": "none", "id": "p_scan2"}
    said = {"not_found": True, "text": "Not found. Page 3 could not be read."}
    assert run.verdict(unread, said, None) == "right"
    assert run.verdict(unread, {"not_found": True, "text": "Not found."}, None) == "wrong"


def test_a_quote_with_letters_in_the_old_wrong_order_still_counts() -> None:
    text = run.pairs("إجازة خمسة وأربعون يومًا للأشخاص ذوي الإعاقة")
    assert run.reached("خمسة وأربعون مويًا لألشخاص ذوي اإلعاقة", text)
    assert not run.reached("مدة 21 شهرا", run.pairs("مدة 12 شهرا"))
