"""The committed test set must match the corpus and pass every check; checks must bite."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.evaluation.dataset import EvalQuestion, SourceRef, load_jsonl
from eval.datasets.build import OUTPUT, build
from eval.datasets.consistency import CorpusIndex, check_against_corpus, coverage_problems
from eval.datasets.validate import validate


@pytest.fixture(scope="session")
def index(corpus: Path) -> CorpusIndex:
    return CorpusIndex.load(corpus)


@pytest.fixture(scope="session")
def committed() -> list[EvalQuestion]:
    questions, errors = load_jsonl(OUTPUT)
    assert errors == []
    return questions


def test_committed_file_is_up_to_date(corpus: Path, committed: list[EvalQuestion]) -> None:
    built, problems = build(corpus)
    assert problems == []
    assert [q.model_dump() for q in built] == [q.model_dump() for q in committed], (
        "eval/datasets/synthetic_v1.jsonl is stale: run `make dataset`"
    )


def test_validator_passes(corpus: Path) -> None:
    assert validate(OUTPUT, corpus) == []


def test_size_and_language_mix(committed: list[EvalQuestion]) -> None:
    assert 100 <= len(committed) <= 130
    ar = sum(q.language == "ar" for q in committed) / len(committed)
    assert 0.65 <= ar <= 0.75


def _with(q: EvalQuestion, **update: object) -> EvalQuestion:
    return EvalQuestion.model_validate({**q.model_dump(), **update})


def _by_id(questions: list[EvalQuestion], qid: str) -> EvalQuestion:
    return next(q for q in questions if q.id == qid)


def test_consistency_catches_mistakes(index: CorpusIndex, committed: list[EvalQuestion]) -> None:
    q092 = _by_id(committed, "q092")  # scanned report p.1, must contain "14"
    q160 = _by_id(committed, "q160")  # version test
    q170 = _by_id(committed, "q170")  # permission test
    q017 = _by_id(committed, "q017")
    bad = [
        _with(q092, answer_must_contain=["15"]),
        _with(q092, expected_sources=[SourceRef(file=q092.expected_sources[0].file, page=2)]),
        _with(
            q017,
            id="q017b",
            expected_sources=[SourceRef(file="pdf/annual_report_2025.pdf", page=1)],
        ),
        _with(
            q160,
            forbidden_sources=["hr/leave_policy_v2.docx"],
            expected_sources=[
                {"file": "hr/leave_policy_v1.docx", "section": "سياسة الإجازات > الإجازة السنوية"}
            ],
        ),
        _with(q170, user_role="hr"),
        _with(q017, user_role="nobody"),
        _with(
            q017,
            expected_sources=[{"file": "pdf/restricted/restructuring_plan_2027.pdf", "page": 1}],
        ),
    ]
    errs = check_against_corpus(bad, index)
    joined = "\n".join(errs)
    assert "must-contain value '15'" in joined
    # p.2 is a real placement (another fact), so the location is valid; the value check bites.
    assert "q092: must-contain value '14' not found" in joined
    assert "q017b: source pdf/annual_report_2025.pdf p.1 matches no manifest placement" in joined
    assert "superseded version" in joined
    assert "which is the latest version" in joined
    assert "hr CAN see" in joined
    assert "unknown role" in joined
    assert "cannot see source" in joined


def test_coverage_catches_imbalance(committed: list[EvalQuestion]) -> None:
    only_facts = [q for q in committed if q.category.value == "fact"]
    problems = coverage_problems(only_facts)
    assert any("minimum" in p for p in problems)
