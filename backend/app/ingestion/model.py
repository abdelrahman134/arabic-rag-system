"""Format-independent parse result: units made of typed blocks, rendered to Markdown.

Every parser produces a :class:`ParsedDocument`. A unit is the unit of citation and
quality control (PDF page, slide, sheet, Word/Markdown/HTML section, text file, image).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

BlockKind = Literal[
    "heading",
    "paragraph",
    "list_item",
    "table",
    "text_box",
    "footnote",
    "notes",
    "image",
    "chart",
    "caption",
]
UnitKind = Literal["page", "slide", "sheet", "section", "image", "text"]


class Block(BaseModel):
    """One structural element. Tables keep their rows; images keep a storage key for OCR."""

    kind: BlockKind
    text: str = ""
    level: int | None = None  # heading level
    rows: list[list[str]] | None = None  # table / chart grid, first row = header row(s)
    header_rows: int = 1
    image_key: str | None = None  # stored image (for OCR / vision)
    bbox: tuple[float, float, float, float] | None = None  # PDF: l, t, r, b in points
    line_start: int | None = None  # text files: 1-based line range
    line_end: int | None = None

    def markdown(self) -> str:
        """Markdown rendering (tables as pipe tables)."""
        if self.kind == "heading":
            return f"{'#' * min(max(self.level or 1, 1), 6)} {self.text.strip()}"
        if self.kind in ("table", "chart") and self.rows:
            return table_markdown(self.rows, self.header_rows)
        if self.kind == "list_item":
            return f"- {self.text.strip()}"
        if self.kind == "footnote":
            return f"[^] {self.text.strip()}"
        if self.kind == "notes":
            return f"> {self.text.strip()}"
        if self.kind == "image":
            return self.text.strip()  # filled by OCR/vision later; empty until then
        return self.text.strip()


class ParsedUnit(BaseModel):
    """A citeable unit and its content."""

    kind: UnitKind
    page: int | None = None
    slide: int | None = None
    sheet: str | None = None
    heading_path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    blocks: list[Block] = Field(default_factory=list)
    has_text_layer: bool = True  # False: scanned page / image -> needs OCR
    page_image_key: str | None = None  # rendered page image (PDF) for OCR and preview
    flags: dict[str, Any] = Field(default_factory=dict)

    def markdown(self) -> str:
        """The unit's clean Markdown."""
        return "\n\n".join(m for b in self.blocks if (m := b.markdown()))

    def plain_text(self) -> str:
        """Text without Markdown syntax (for quality scoring and CER)."""
        parts: list[str] = []
        for b in self.blocks:
            if b.rows:
                parts += [" ".join(c for c in row if c) for row in b.rows]
            elif b.text:
                parts.append(b.text)
        return "\n".join(p for p in parts if p.strip())


class ParsedDocument(BaseModel):
    """Parser output for a whole file."""

    units: list[ParsedUnit] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)  # title, author, comments, ...
    warnings: list[str] = Field(default_factory=list)
    engine: str = ""


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def table_markdown(rows: list[list[str]], header_rows: int = 1) -> str:
    """Pipe table. Multi-row headers are joined per column with ' / '."""
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    grid = [[_cell(c) for c in r] + [""] * (width - len(r)) for r in rows]
    h = max(1, min(header_rows, len(grid)))
    header = [" / ".join(dict.fromkeys(x for x in col if x)) for col in zip(*grid[:h], strict=True)]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in grid[h:]]
    return "\n".join(lines)
