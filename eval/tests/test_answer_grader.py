"""Grader rules for the answer evaluation (no models needed)."""

from __future__ import annotations

from typing import Any

from app.evaluation.dataset import EvalQuestion
from eval.answer_eval import contains, rescore_row


def test_number_words_equal_digits() -> None:
    assert contains("بلغ عدد الحوادث أربعة حوادث [2].", "4")
    assert contains("There were four incidents.", "4")
    assert contains("وعشرون موظفا", "20")
    assert contains("4 incidents", "four")
    assert not contains("ثلاثة حوادث", "4")


def test_name_accepted_for_id_from_expected_answer() -> None:
    expected = "P-2026-02 (Cooling tower refurbishment) with 2,925,000 SAR."
    answer = "The largest is Cooling tower refurbishment [1]."
    assert contains(answer, "P-2026-02", expected)
    assert not contains(answer, "P-2026-02")  # no expected answer -> no alias
    assert not contains("The largest is Office fit-out.", "P-2026-02", expected)


def _row(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "q1",
        "category": "unanswerable",
        "answer": "عدد الموظفين 20 [1].",
        "not_found": False,
        "correct": False,
        "n_cited": 1,
        "cited_files": ["hr/staff_directory.xlsx"],
        "expected_files": [],
        "citation_file_ok": None,
        "citation_loc_ok": None,
        "citations_all_files": None,
    }
    return base | kw


def test_rescore_relabelled_question() -> None:
    q = EvalQuestion.model_validate(
        {
            "id": "q1",
            "category": "table_calc",
            "language": "ar",
            "question": "كم عدد موظفي فرع جدة؟",
            "expected_answer": "20",
            "answer_must_contain": ["20"],
            "expected_sources": [{"file": "hr/staff_directory.xlsx"}],
        }
    )
    r = rescore_row(q, _row())
    assert r["correct"] and not r["must_refuse"] and not r["false_refusal"]
    assert r["citation_file_ok"] and r["citation_loc_ok"]
