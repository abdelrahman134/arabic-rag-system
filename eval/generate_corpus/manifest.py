"""Corpus manifest: the ground truth of what was generated and where every fact lives.

``manifest.json`` is written next to the generated files. The test-set builder resolves
each question's expected sources from it, and ``verify.py`` re-extracts each file with
independent libraries to prove that every placement is real.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.evaluation.dataset import SourceRef

ExpectedStatus = Literal["ready", "needs_review", "failed"]

# How a placement can be verified:
#   text          - evidence is in the file's text layer at the given location
#   ocr_only      - evidence exists only as pixels (image, scan, image-only slide); the
#                   verifier asserts it is ABSENT from the text layer
#   unreadable    - file is expected to fail ingestion (encrypted/corrupt); not checkable
PlacementCheck = Literal["text", "ocr_only", "unreadable"]


class Placement(BaseModel):
    """One occurrence of a fact in a document."""

    model_config = ConfigDict(extra="forbid")

    fact_id: str
    ref: SourceRef
    evidence: str = Field(description="Exact text as written in the document")
    check: PlacementCheck = "text"
    part: Literal["body", "table", "text_box", "footnote", "notes", "image", "chart", "header"] = (
        "body"
    )


class FileEntry(BaseModel):
    """One generated file."""

    model_config = ConfigDict(extra="forbid")

    path: str
    title: str
    format: str
    languages: list[Literal["ar", "en"]]
    features: list[str] = Field(default_factory=list)
    allowed_roles: list[str]
    expected_status: ExpectedStatus = "ready"
    expected_status_reason: str | None = None
    document_key: str = Field(description="Logical document identity shared across versions")
    version: int = 1
    is_latest: bool = True
    encoding: str | None = None
    password: str | None = None
    source_of: str | None = Field(
        default=None, description="For converted legacy files: the modern file it came from"
    )
    placements: list[Placement] = Field(default_factory=list)


class Manifest(BaseModel):
    """Everything the generator produced."""

    model_config = ConfigDict(extra="forbid")

    generator_version: str
    seed: int
    roles: list[str]
    facts: dict[str, str] = Field(description="fact_id -> human description")
    computed: dict[str, str] = Field(
        default_factory=dict, description="Values computed from generated table data"
    )
    files: list[FileEntry] = Field(default_factory=list)

    def file(self, path: str) -> FileEntry:
        """Look up a file entry by relative path."""
        for f in self.files:
            if f.path == path:
                return f
        raise KeyError(path)

    def placements_of(self, fact_id: str) -> list[tuple[FileEntry, Placement]]:
        """All (file, placement) pairs for a fact."""
        return [(f, p) for f in self.files for p in f.placements if p.fact_id == fact_id]

    def save(self, path: Path) -> None:
        """Write as pretty UTF-8 JSON."""
        path.write_text(
            json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=1) + "\n", "utf-8"
        )

    @classmethod
    def load(cls, path: Path) -> Manifest:
        """Read a manifest written by :meth:`save`."""
        return cls.model_validate_json(path.read_text("utf-8"))
