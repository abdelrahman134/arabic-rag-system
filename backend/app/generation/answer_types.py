"""What the pipeline returns, and the texts every lane shares."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

NOT_FOUND = {
    "ar": "لم يتم العثور على هذه المعلومة في المستندات المتاحة.",
    "en": "This information was not found in the available documents.",
}


FROM_VERSION = {"ar": "ملاحظة: مصدر الإجابة إصدار سابق: ", "en": "Note: from an earlier version: "}
NO_EARLIER_VERSION = {
    "ar": "ملاحظة: لم أجد إصدارًا أقدم يجيب عن السؤال، وهذه إجابة الإصدار الحالي.",
    "en": "Note: no earlier version that answers this was found; this is the current version.",
}


LANG_NAME = {"ar": "Arabic", "en": "English"}


@dataclass
class SourceRef:
    """A numbered source given to the generator."""

    n: int
    kind: str  # section | summary | sql | document
    file_name: str
    version_id: str
    document_id: str
    page: int | None = None
    slide: int | None = None
    sheet: str | None = None
    heading_path: str | None = None
    chunk_ids: list[str] = field(default_factory=list)
    text: str = ""
    #: The passages of ``text`` that the search found, best first.
    core: list[str] = field(default_factory=list)
    #: Last page, when the source covers several.
    page_to: int | None = None
    #: True when the page this source comes from is a structurally unreliable
    #: table or corrupt extraction: its numbers may not be quoted as authoritative.
    unreliable: bool = False
    #: Table, chart and track of a vessel answer (app.understanding.visual).
    data: dict[str, Any] | None = None
    #: Which version this is, when the document has more than one.
    version: str = ""
    superseded: bool = False
    #: The newest version, but its date of effect has not come yet.
    pending: bool = False
    #: Numbers of a scanned page that could not be confirmed (second engine, column total).
    uncertain: list[str] = field(default_factory=list)
    #: Numbers a calculation was made from (the answer shows only its result).
    calculated_from: list[str] = field(default_factory=list)

    def label(self) -> str:
        """Human-readable location."""
        loc = (
            f"pages {self.page}-{self.page_to}"
            if self.page and self.page_to and self.page_to > self.page
            else f"page {self.page}"
            if self.page
            else f"slide {self.slide}"
            if self.slide
            else f"sheet {self.sheet}"
            if self.sheet
            else self.heading_path or ""
        )
        return f"{self.file_name}" + (f" — {loc}" if loc else "")


@dataclass
class Answer:
    """Pipeline output."""

    question: str
    standalone_question: str
    language: str
    route: str
    text: str
    not_found: bool
    sources: list[SourceRef]
    cited: list[int]
    invalid_citations: int = 0
    citations_reattached: int = 0
    language_fix: str | None = None  # None | regenerated | translated | failed
    sql: str | None = None
    llm_error: str | None = None
    #: how new the vessel data is; added below the answer
    freshness: str = ""
    timings_ms: dict[str, float] = field(default_factory=dict)
    retrieval_candidates: list[dict[str, Any]] = field(default_factory=list)
    #: Why the answer is absent or limited (app.generation.answer_state).
    answer_state: str | None = None
    #: Deterministic claim-verification summary (Phase 3.7; never the raw ledger).
    verification: dict[str, Any] | None = None
    #: Coverage/limitations statements that are safe for the caller to see.
    coverage: list[str] | None = None
    #: How the question was understood (public form, no SQL) and clickable clarifications.
    meaning: dict[str, Any] | None = None
    choices: list[str] = field(default_factory=list)
