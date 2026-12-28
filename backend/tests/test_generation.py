"""Query pipeline rules enforced in code (no real LLM, no database)."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from typing import Any

import pytest

from app.generation import pipeline as gp
from app.generation.table_sql import SQLRejected, invented_constants, validate
from app.ingestion.enrich import EnrichResult


def _src(n: int) -> gp.SourceRef:
    return gp.SourceRef(n, "section", f"f{n}.pdf", f"v{n}", f"d{n}", page=n, text="x")


def test_finish_keeps_valid_citations_and_removes_invalid() -> None:
    a = gp._finish(
        "q",
        "q",
        "ar",
        "fact",
        "مدة الإجازة 30 يوماً [1]. وتُرحّل 15 يوماً [2][7].",
        [_src(1), _src(2)],
        None,
    )
    assert a.cited == [1, 2] and a.invalid_citations == 1 and "[7]" not in a.text
    assert not a.not_found


@pytest.mark.parametrize(
    "lang,text",
    [
        ("ar", "لم يتم العثور على هذه المعلومة في المستندات المتاحة."),
        ("en", "Sorry. This information was not found in the available documents."),
        (
            "en",
            "لم يتم العثور على هذه المعلومة في المستندات المتاحة.",
        ),  # wrong language: normalised
    ],
)
def test_not_found_detected_and_normalised(lang: str, text: str) -> None:
    a = gp._finish("q", "q", lang, "fact", text, [_src(1)], None)
    assert a.not_found and a.text == gp.NOT_FOUND[lang] and a.cited == []


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE t1",
        "SELECT * FROM t1; DELETE FROM t1",
        "COPY t1 TO 'x.csv'",
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM secret_table",
        "ATTACH 'x.db' AS y",
        "PRAGMA database_list",
    ],
)
def test_sql_validation_rejects(sql: str) -> None:
    with pytest.raises(SQLRejected):
        validate(sql, {"t1"})


def test_sql_validation_accepts_select_and_with() -> None:
    assert validate('SELECT count(*) FROM "t1" WHERE "dept" = \'IT\';', {"t1"})
    assert validate("WITH x AS (SELECT * FROM t1) SELECT count(*) FROM x", {"t1", "x"})


@pytest.mark.parametrize(
    ("sql", "question", "found"),
    [
        # "How many days of annual leave do employees get?" was answered with 30 * 30 = 900
        ('SELECT SUM(CAST("d" AS INTEGER)) * 30 AS n FROM "t1"', "How many days?", ["30"]),
        ('WITH x AS (SELECT "a" / 7 AS w FROM t1) SELECT w FROM x', "How many weeks?", ["7"]),
        ('SELECT "a" * CAST(30 AS INTEGER) FROM "t1"', "How many days?", ["30"]),
        ('SELECT 42 AS answer FROM "t1"', "How many days?", ["42"]),
        ('SELECT "a" * 12 FROM "t1"', "What is the cost for 12 months?", []),
        ('SELECT "a" * 12 FROM "t1"', "كم التكلفة خلال ١٢ شهراً؟", []),
        ('SELECT 100.0 * sum("a") / sum("b") FROM "t1"', "What share?", []),
        ('SELECT "a" / 1000000 FROM "t1" WHERE "b" > 7 LIMIT 5', "In millions?", []),
        ("SELECT substring(\"a\", 1, 4) FROM \"t1\"", "Which year?", []),
    ],
)
def test_invented_constants_in_sql_are_found(sql: str, question: str, found: list[str]) -> None:
    assert invented_constants(sql, question) == found


class _FakeLLM:
    model_label = "fake:model"

    def __init__(self, replies: dict[str, list[str | None]]) -> None:
        self.replies = replies
        self.calls: list[str] = []

    def complete(
        self,
        session: Any,
        prompt: Any,
        values: dict[str, str],
        stats: Counter[str],
        no_think: bool = False,
    ) -> EnrichResult:
        self.calls.append(prompt.name)
        text = self.replies.get(prompt.name, ["{}"]).pop(0)
        return EnrichResult(text, "ok" if text else "failed", None if text else "down")


@contextmanager
def _session() -> Any:
    class S:
        def commit(self) -> None:
            pass

    yield S()


def _pipe(replies: dict[str, list[str | None]]) -> tuple[gp.QueryPipeline, _FakeLLM]:
    from app.core.settings import Settings

    llm = _FakeLLM(replies)
    p = gp.QueryPipeline(Settings(), None, _session, None, llm=llm)  # type: ignore[arg-type]
    return p, llm


def test_language_post_check_regenerates_then_translates() -> None:
    p, llm = _pipe({"answer_en": ["Annual leave is 30 days [1]."], "translate_answer": []})
    text, fix = p._language_check(
        "الإجازة السنوية 30 يوماً [1].",
        "en",
        "answer_en",
        {"task": "", "sources": "", "question": "q"},
        {},
    )
    assert fix == "regenerated" and text.startswith("Annual")
    p, llm = _pipe(
        {
            "answer_en": ["لا تزال بالعربية [1]."],
            "translate_answer": ["Annual leave is 30 days [1]."],
        }
    )
    text, fix = p._language_check(
        "الإجازة 30 يوماً [1].", "en", "answer_en", {"task": "", "sources": "", "question": "q"}, {}
    )
    assert fix == "translated" and "[1]" in text
    assert llm.calls == ["answer_en", "translate_answer"]


def test_diverse_sections_for_compare() -> None:
    from app.retrieval.search import Hit, Section

    def sec(doc: str) -> Section:
        h = Hit("c", doc, "v", f"{doc}.pdf", 1, None, None, None, "t", "", None, [1], 0.0)
        return Section(None, "t", [h])

    out = gp._diverse(
        [sec("a"), sec("a"), sec("a"), sec("b"), sec("c"), sec("d")], per_doc=2, docs=3
    )
    assert [s.hits[0].document_id for s in out] == ["a", "a", "b", "c"]


def _text_src(text: str) -> gp.SourceRef:
    return gp.SourceRef(1, "chunk", "a.pdf", "v", "d", text=text)


VALUES = {"task": "", "sources": "", "question": "q"}


def test_invented_number_is_removed_not_annotated() -> None:
    p, _ = _pipe({"answer_ar": ["الإجازة 30 يومًا [1]. والمكافأة 7450 ريالًا [1]."]})
    text = p._number_check(
        "الإجازة 30 يومًا [1]. والمكافأة 7450 ريالًا [1].",
        "كم مدة الإجازة؟", "ar", [_text_src("مدة الإجازة السنوية 30 يومًا.")], "answer_ar", VALUES, {},
    )
    assert "30" in text and "7450" not in text


def test_answer_of_only_invented_numbers_becomes_not_found() -> None:
    p, _ = _pipe({"answer_en": ["The bonus is 7450 riyals [1]."]})
    text = p._number_check(
        "The bonus is 7450 riyals [1].", "What is the bonus?", "en",
        [_text_src("Annual leave is 30 days.")], "answer_en", VALUES, {},
    )
    assert text == gp.NOT_FOUND["en"]


def test_own_small_counts_are_kept() -> None:
    p, _ = _pipe({"answer_en": [None]})
    text = "There are 3 conditions: age, licence and insurance [1]."
    out = p._number_check(
        text, "What are the conditions?", "en",
        [_text_src("Conditions: age, licence, insurance.")], "answer_en", VALUES, {},
    )
    assert out.startswith(text)


def test_time_budget_skips_optional_calls_but_not_the_language_fix() -> None:
    p, llm = _pipe({"translate_answer": ["الإجازة 30 يومًا [1]."], "answer_ar": ["x"]})
    p.settings.answer_budget_seconds = 0.001
    p._clock.start = -1e9
    assert p._completeness_check(
        "a and b", "compare a and b", "en", [_text_src("a")], "answer_en", VALUES, {}
    ) == "a and b"
    text, fix = p._language_check("Leave is 30 days [1].", "ar", "answer_ar", VALUES, {})
    assert (text, fix) == ("الإجازة 30 يومًا [1].", "translated")
    assert llm.calls == ["translate_answer"]
