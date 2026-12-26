"""Finding E: the evaluation must measure what it claims to measure."""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in ("eval/phase37", "eval/ssb/question_bank"):
    sys.path.insert(0, str(ROOT / p))

import build_document_sets as sets  # noqa: E402
import run_document_eval as docs  # noqa: E402
from run_question_bank_eval import stratified  # noqa: E402

from eval.ssb.question_bank import scoring as bank  # noqa: E402

FACTS = {k: f"{k} = 12 (Al Noor)" for k in sets.TOPICS}


def test_arabic_items_are_arabic() -> None:
    items = [x for x in sets.generated_items(FACTS, {}) if x["lang"] == "ar"]
    plain = [x for x in items if x["category"] != "mixed_language"]
    mixed = [x for x in items if x["category"] == "mixed_language"]
    assert plain and mixed and len(mixed) <= len(items) / 5
    for x in plain:
        latin = re.findall(r"[A-Za-z]{3,}", x["question"])
        assert set(latin) <= {"Falcon", "Sprint"}, x["question"]


def test_every_topic_has_an_arabic_question() -> None:
    assert set(sets.TOPICS) == set(sets.AR_QUESTIONS)


def _answer(text: str, not_found: bool, files: list[str]) -> Any:
    return SimpleNamespace(
        text=text, not_found=not_found, answer_state="not_retrieved" if not_found else None,
        sources=[SimpleNamespace(file_name=f, text="", n=i + 1) for i, f in enumerate(files)],
    )


def test_correct_refusal_passes_without_a_source() -> None:
    """doc019_doc_restricted_denied / doc035_doc_salary_denied failed for refusing correctly."""
    item = {"expect_not_found": True, "source_files": ["hr/salary_scale_confidential.xlsx"]}
    assert docs.check(item, _answer("لم يتم العثور على هذه المعلومة.", True, []))["passed"]


def test_refusal_that_shows_the_forbidden_source_fails() -> None:
    item = {"expect_not_found": True, "source_files": ["hr/salary_scale_confidential.xlsx"]}
    r = docs.check(item, _answer("not found", True, ["salary_scale_confidential.xlsx"]))
    assert not r["passed"]


def test_answer_still_needs_its_source() -> None:
    item = {"source_files": ["hr/leave_policy_v2.docx"], "must_numbers": ["30"]}
    assert not docs.check(item, _answer("30 days", False, ["other.docx"]))["passed"]


def test_limited_run_covers_every_category_and_language() -> None:
    items = [
        {"id": f"{c}-{lang}-{i}", "category": c, "language": lang}
        for c, n in (("big", 500), ("mid", 40), ("tiny", 1)) for lang in ("en", "ar")
        for i in range(n)
    ]
    got = stratified(items, 30, seed=1)
    count = Counter((x["category"], x["language"]) for x in got)
    assert len(got) == 30 and len(count) == 6
    assert count["tiny", "en"] == 1 and count["big", "en"] - count["mid", "en"] <= 1
    assert got == stratified(items, 30, seed=1)


@pytest.mark.parametrize(
    ("answer", "ok"),
    [("10.88 knots", True), ("10.881 knots", True), ("10.9 knots", False), ("11 knots", False),
     ("10.87 knots", False)],
)
def test_speed_has_one_tolerance(answer: str, ok: bool) -> None:
    assert bank.has_number(answer, 10.8805, bank._kind("average_sog_knots")) is ok


def test_counts_stay_exact() -> None:
    assert bank._kind("count") == "count"
    assert not bank.has_number("304 fixes", 305, bank._kind("fix_count"))
