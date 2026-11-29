from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.evaluation.dataset import (
    EvalQuestion,
    SourceRef,
    json_schema,
    load_jsonl,
    validate_rows,
    write_jsonl,
)


def q(**kw: Any) -> EvalQuestion:
    base: dict[str, Any] = {
        "id": "t1",
        "category": "fact",
        "language": "ar",
        "question": "كم عدد أيام الإجازة؟",
        "expected_answer": "30 يوماً",
        "expected_sources": [{"file": "hr/a.docx", "section": "الإجازات"}],
    }
    base.update(kw)
    return EvalQuestion.model_validate(base)


def test_minimal_valid() -> None:
    assert q().user_role == "chat_user"


@pytest.mark.parametrize(
    ("kw", "msg"),
    [
        ({"expected_sources": []}, "at least one expected source"),
        ({"expect_not_found": True}, "no expected sources"),
        ({"language": "en"}, "looks like 'ar'"),
        ({"follow_up_of": "t0"}, "set together"),
        ({"category": "follow_up"}, "requires follow_up_of"),
        ({"category": "version"}, "forbidden_sources"),
        ({"category": "permission"}, "forbidden_sources"),
        ({"category": "unanswerable"}, "expect_not_found"),
        ({"category": "compare"}, ">= 2 files"),
        ({"forbidden_sources": ["hr/a.docx"]}, "both expected and forbidden"),
        ({"category": "chitchat"}, "chitchat"),
        ({"id": "bad id!"}, "pattern"),
        ({"surprise": 1}, "Extra inputs"),
    ],
)
def test_rules(kw: dict[str, Any], msg: str) -> None:
    with pytest.raises(ValidationError, match=msg):
        q(**kw)


@pytest.mark.parametrize(
    "ref",
    [
        {"file": "a.pdf", "page": 1, "slide": 2},
        {"file": "a.txt", "line_start": 3},
        {"file": "a.txt", "line_start": 5, "line_end": 4},
        {"file": "/abs/a.pdf"},
        {"file": "a\\b.pdf"},
        {"file": "a.pdf", "page": 0},
    ],
)
def test_bad_source_refs(ref: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SourceRef.model_validate(ref)


def test_compare_needs_all_and_two_files() -> None:
    ok = q(
        category="compare",
        source_match="all",
        expected_sources=[{"file": "a.pdf", "page": 1}, {"file": "b.pdf", "page": 2}],
    )
    assert len(ok.expected_sources) == 2


def test_cross_row_rules() -> None:
    parent = q(id="p")
    child = q(
        id="c", category="follow_up", follow_up_of="p", standalone_question="كم عدد أيام الإجازة؟"
    )
    orphan = q(
        id="o", category="follow_up", follow_up_of="zz", standalone_question="كم عدد أيام الإجازة؟"
    )
    other_role = q(
        id="r",
        category="follow_up",
        follow_up_of="p",
        user_role="hr",
        standalone_question="كم عدد أيام الإجازة؟",
    )
    msgs = [e.message for e in validate_rows([parent, child, orphan, other_role, q(id="p")])]
    assert any("not an earlier question" in m for m in msgs)
    assert any("parent's role" in m for m in msgs)
    assert any("duplicate id" in m for m in msgs)
    assert len(msgs) == 3


def test_roundtrip_and_line_numbers(tmp_path: Path) -> None:
    path = tmp_path / "d.jsonl"
    write_jsonl(path, [q(id="a"), q(id="b")])
    questions, errors = load_jsonl(path)
    assert errors == [] and [x.id for x in questions] == ["a", "b"]
    assert "كم" in path.read_text("utf-8")  # Arabic not escaped
    with path.open("a", encoding="utf-8") as fh:
        fh.write("{not json}\n")
        fh.write(json.dumps({"id": "c", "category": "fact"}) + "\n")
    _, errors = load_jsonl(path)
    assert {e.line for e in errors} == {3, 4}


def test_json_schema_exports() -> None:
    schema = json_schema()
    assert "rag-eval-question" in str(schema["$id"])
    assert "category" in schema["required"]  # type: ignore[operator]
