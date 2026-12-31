"""Feedback review: nothing unverified and no real vessel name reaches the example bank."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.understanding.entities import EntityIndex, Identity
from app.understanding.examples import load
from app.understanding.review import export_rows, import_rows, to_example

INDEX = EntityIndex([Identity("NORDIC SECRET", "257000111", None, frozenset({"tracked"}))])
ROW = {
    "verified": True,
    "question": "قد إيه أسرع حاجة وصلت لها NORDIC SECRET؟",
    "meaning": {
        "domain": "vessel_data",
        "metric": "speed",
        "agg": "max",
        "vessels": ["NORDIC SECRET"],
    },
}


def test_export_has_one_unverified_row_per_question() -> None:
    items = [("q1", "a", "bad"), ("q1", "b", ""), ("q2", "c", "")]
    rows = export_rows(items, lambda _q: {"domain": "documents"})
    assert [r["question"] for r in rows] == ["q1", "q2"]
    assert not any(r["verified"] for r in rows)


def test_import_takes_verified_rows_only_and_hides_the_real_vessel(tmp_path: Path) -> None:
    target = tmp_path / "u" / "v.jsonl"
    rows = [ROW, ROW, ROW | {"verified": False, "question": "other"}, ROW | {"verified": "yes"}]
    assert import_rows(rows, INDEX, target) == (1, [])
    assert "NORDIC" not in target.read_text(encoding="utf-8")
    (e,) = load(target)
    assert "PEARL KARIM" in e.question and "VESSEL" in e.masked
    assert e.meaning["vessels"] == ["PEARL KARIM"]
    assert import_rows(rows, INDEX, target) == (0, [])  # importing twice adds nothing


@pytest.mark.parametrize(
    "change",
    [
        {"meaning": {"domain": "vessel_data", "dataset": "nonsense"}},
        {"meaning": None},
        {"question": "What is the speed of MMSI 257000111?"},
        {"question": "What is its speed?"},
    ],
)
def test_bad_rows_are_reported_not_stored(tmp_path: Path, change: dict[str, Any]) -> None:
    target = tmp_path / "v.jsonl"
    n, problems = import_rows([json.loads(json.dumps(ROW | change))], INDEX, target)
    assert n == 0 and len(problems) == 1 and not target.exists()


def test_example_is_usable_by_the_parser() -> None:
    e = to_example(ROW, INDEX)
    assert e["lang"] == "ar" and e["m"]["agg"] == "max" and e["numbers"] == []
