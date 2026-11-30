"""Evaluation test-set schema (one JSON object per line in ``eval/datasets/*.jsonl``).

The same schema is used for the synthetic test set and for the client's own questions
entered on the admin Evaluation page, so it must not depend on the synthetic corpus.
Row-level rules live in :class:`EvalQuestion` validators; cross-row rules (unique ids,
follow-up references) in :func:`validate_rows`.
"""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.language import detect_language

SCHEMA_VERSION = "1.0"


class Category(StrEnum):
    """What a question tests. Reports break metrics down by category."""

    FACT = "fact"  # a fact stated in running text
    TABLE_FACT = "table_fact"  # a value read from a table (any format)
    TABLE_CALC = "table_calc"  # needs a calculation over table rows
    OCR_IMAGE = "ocr_image"  # answer only in an image / scan / image-only slide
    CROSS_LINGUAL = "cross_lingual"  # question language differs from the source language
    COMPARE = "compare"  # needs two or more documents
    SUMMARY = "summary"  # summary of an identified document
    FOLLOW_UP = "follow_up"  # depends on the previous turn
    VERSION = "version"  # must use the latest version only
    PERMISSION = "permission"  # restricted content; leak test
    UNANSWERABLE = "unanswerable"  # not in any accessible document
    METADATA = "metadata"  # about the documents themselves
    CHITCHAT = "chitchat"  # greetings/thanks: short reply, no retrieval
    CONFLICTING_SOURCES = "conflicting_sources"  # documents disagree: give both values + cite both


class Route(StrEnum):
    """Query-router routes (CLAUDE.md §7)."""

    FACT = "fact"
    SUMMARY = "summary"
    COMPARE = "compare"
    TABLE_CALC = "table_calc"
    METADATA = "metadata"
    CHITCHAT = "chitchat"


class SourceRef(BaseModel):
    """A location inside a document.

    Exactly one locator kind may be set, or none (= the whole document):
    ``page`` (PDF), ``slide`` (PowerPoint), ``sheet`` (Excel/CSV), ``section`` (Word,
    Markdown, HTML: heading path joined with " > "), or ``line_start``/``line_end``
    (plain text and logs, 1-based, inclusive).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    file: str = Field(min_length=1, description="Path relative to the corpus root, '/'-separated")
    page: int | None = Field(default=None, ge=1)
    slide: int | None = Field(default=None, ge=1)
    sheet: str | None = None
    section: str | None = None
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _one_locator(self) -> Self:
        if (self.line_start is None) != (self.line_end is None):
            raise ValueError("line_start and line_end must be set together")
        if (
            self.line_start is not None
            and self.line_end is not None
            and self.line_end < self.line_start
        ):
            raise ValueError("line_end must be >= line_start")
        kinds = [
            self.page is not None,
            self.slide is not None,
            self.sheet is not None,
            self.section is not None,
            self.line_start is not None,
        ]
        if sum(kinds) > 1:
            raise ValueError("set at most one of page / slide / sheet / section / lines")
        if "\\" in self.file or self.file.startswith("/"):
            raise ValueError("file must be a relative path with '/' separators")
        return self

    def label(self) -> str:
        """Human-readable location, e.g. ``report.pdf p.3``."""
        if self.page is not None:
            return f"{self.file} p.{self.page}"
        if self.slide is not None:
            return f"{self.file} slide {self.slide}"
        if self.sheet is not None:
            return f"{self.file} sheet '{self.sheet}'"
        if self.section is not None:
            return f"{self.file} § {self.section}"
        if self.line_start is not None:
            return f"{self.file} lines {self.line_start}-{self.line_end}"
        return self.file


class EvalQuestion(BaseModel):
    """One evaluation question with its expected answer and sources."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    category: Category
    language: Literal["ar", "en"] = Field(description="Language of the question = answer")
    question: str = Field(min_length=2)
    expected_answer: str = Field(
        description="Reference answer in the question's language (for correctness judging)"
    )
    answer_must_contain: list[str] = Field(
        default_factory=list,
        description="Exact values (numbers, names, codes) the answer must contain. "
        "Compared after digit/diacritic normalisation; 'a|b' lists acceptable alternatives.",
    )
    expected_sources: list[SourceRef] = Field(default_factory=list)
    source_match: Literal["any", "all"] = Field(
        default="any",
        description="'any': retrieving one listed source is a hit; 'all': every listed "
        "file must be retrieved (comparisons).",
    )
    forbidden_sources: list[str] = Field(
        default_factory=list,
        description="Files that must NOT be retrieved or cited (restricted, superseded).",
    )
    expect_not_found: bool = False
    user_role: str = Field(default="chat_user", min_length=1)
    follow_up_of: str | None = None
    standalone_question: str | None = Field(
        default=None, description="Expected condensed form of a follow-up question"
    )
    expected_route: Route | None = None
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def _consistency(self) -> Self:
        if self.expect_not_found:
            if self.expected_sources or self.answer_must_contain:
                raise ValueError("expect_not_found questions must have no expected sources/values")
        elif not self.expected_sources and self.category is not Category.CHITCHAT:
            raise ValueError("answerable questions need at least one expected source")
        if self.category is Category.CHITCHAT and (
            self.expected_sources
            or self.expect_not_found
            or self.expected_route is not Route.CHITCHAT
        ):
            raise ValueError("chitchat needs route 'chitchat', no sources, and not not-found")
        if (self.follow_up_of is None) != (self.standalone_question is None):
            raise ValueError("follow_up_of and standalone_question must be set together")
        if self.category is Category.FOLLOW_UP and self.follow_up_of is None:
            raise ValueError("category follow_up requires follow_up_of")
        if self.category in (Category.PERMISSION, Category.VERSION) and not self.forbidden_sources:
            raise ValueError(f"category {self.category.value} requires forbidden_sources")
        if self.category is Category.UNANSWERABLE and not self.expect_not_found:
            raise ValueError("category unanswerable requires expect_not_found=true")
        if self.category is Category.COMPARE:
            files = {s.file for s in self.expected_sources}
            if self.source_match != "all" or len(files) < 2:
                raise ValueError("compare questions need source_match='all' and >= 2 files")
        if self.category is Category.CONFLICTING_SOURCES:
            files = {s.file for s in self.expected_sources}
            if self.source_match != "all" or len(files) < 2 or len(self.answer_must_contain) < 2:
                raise ValueError(
                    "conflicting_sources needs source_match='all', >= 2 files and >= 2 "
                    "must-contain values (one per conflicting value)"
                )
        expected_files = {s.file for s in self.expected_sources}
        if overlap := expected_files & set(self.forbidden_sources):
            raise ValueError(f"files both expected and forbidden: {sorted(overlap)}")
        detected = detect_language(self.question)
        if detected is not None and detected != self.language:
            raise ValueError(f"question looks like '{detected}' but language='{self.language}'")
        if self.standalone_question is not None:
            sq = detect_language(self.standalone_question)
            if sq is not None and sq != self.language:
                raise ValueError("standalone_question must be in the question's language")
        return self


class DatasetError(BaseModel):
    """A validation problem located in a dataset file."""

    line: int | None
    question_id: str | None
    message: str


def validate_rows(questions: list[EvalQuestion]) -> list[DatasetError]:
    """Cross-row checks: unique ids; follow-ups reference an EARLIER question by the same role."""
    errors: list[DatasetError] = []
    seen: dict[str, EvalQuestion] = {}
    for q in questions:
        if q.id in seen:
            errors.append(DatasetError(line=None, question_id=q.id, message="duplicate id"))
        if q.follow_up_of is not None:
            parent = seen.get(q.follow_up_of)
            if parent is None:
                errors.append(
                    DatasetError(
                        line=None,
                        question_id=q.id,
                        message=f"follow_up_of '{q.follow_up_of}' is not an earlier question",
                    )
                )
            elif parent.user_role != q.user_role:
                errors.append(
                    DatasetError(
                        line=None, question_id=q.id, message="follow-up must use the parent's role"
                    )
                )
        seen[q.id] = q
    return errors


def load_jsonl(path: Path) -> tuple[list[EvalQuestion], list[DatasetError]]:
    """Parse and validate a JSONL dataset.

    Returns:
        The valid questions and every error found (row-level errors carry line numbers).
    """
    questions: list[EvalQuestion] = []
    errors: list[DatasetError] = []
    for lineno, raw in enumerate(path.read_text("utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(DatasetError(line=lineno, question_id=None, message=f"bad JSON: {exc}"))
            continue
        try:
            questions.append(EvalQuestion.model_validate(obj))
        except ValidationError as exc:
            qid = obj.get("id") if isinstance(obj, dict) else None
            for err in exc.errors():
                loc = ".".join(str(p) for p in err["loc"])
                errors.append(
                    DatasetError(
                        line=lineno,
                        question_id=qid if isinstance(qid, str) else None,
                        message=f"{loc}: {err['msg']}" if loc else err["msg"],
                    )
                )
    errors.extend(validate_rows(questions))
    return questions, errors


def write_jsonl(path: Path, questions: list[EvalQuestion]) -> None:
    """Write questions as UTF-8 JSONL (Arabic unescaped, defaults omitted)."""
    lines = [
        json.dumps(q.model_dump(mode="json", exclude_defaults=True), ensure_ascii=False)
        for q in questions
    ]
    path.write_text("\n".join(lines) + "\n", "utf-8")


def json_schema() -> dict[str, object]:
    """JSON Schema of one dataset row (for external tools and the UI)."""
    schema = EvalQuestion.model_json_schema()
    schema["$id"] = f"rag-eval-question-{SCHEMA_VERSION}"
    return schema
