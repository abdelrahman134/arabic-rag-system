"""Every table-calculation answer must be reproducible by SQL over the extracted tables."""

from __future__ import annotations

from pathlib import Path

from eval.tables_check import check


def test_sql_reproduces_computed_answers(corpus: Path) -> None:
    rows = check(corpus)
    failed = [r for r in rows if not r[3]]
    assert len(rows) >= 20 and failed == []
