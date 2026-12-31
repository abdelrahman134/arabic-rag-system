"""Sentence-aware, structure-respecting chunking (CLAUDE.md §5.2).

* Sentences are split on . ؟ ? ! ؛ and line breaks (not inside decimals such as 1.2, not
  after common abbreviations such as "م." or "Eng."), then grouped up to
  ``CHUNK_TARGET_TOKENS`` with ``CHUNK_OVERLAP_SENTENCES`` of overlap.
* Chunks never cross unit boundaries (page / slide / sheet / section / text file).
* Headings stay with their content (they open the next chunk).
* Tables are never split unless larger than the target; then they are split by rows with
  the header repeated. Typed tables (sheets/CSV) become 'column: value' row groups.
* Parents: the unit (or consecutive child groups up to ``CHUNK_PARENT_TOKENS``) - the text
  sent to the LLM; children are what is embedded and retrieved.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.core.language import detect_language
from app.ingestion.model import table_markdown

TokenCounter = Callable[[str], int]
_ABBREV = re.compile(
    r"(?:^|\s)(?:م|د|أ|ص|ج|ت|ه|Mr|Mrs|Ms|Dr|Eng|Prof|No|Inc|Ltd|Co|St|vs|e\.g|i\.e|etc)\.$",
    re.IGNORECASE,
)
_END = re.compile(r"([.!?؟؛])(\s+)")


def split_sentences(text: str) -> list[str]:
    """Split text into sentences (Arabic and English rules)."""
    out: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        start = 0
        for m in _END.finditer(line):
            candidate = line[start : m.end(1)]
            if m.group(1) == "." and _ABBREV.search(candidate):
                continue
            out.append(candidate.strip())
            start = m.end()
        tail = line[start:].strip()
        if tail:
            out.append(tail)
    return out


@dataclass
class ChunkDraft:
    """A chunk before persistence."""

    kind: str  # parent | child
    text: str
    tokens: int
    heading_path: str | None
    line_start: int | None = None
    line_end: int | None = None
    is_table: bool = False
    language: str | None = None
    parent_index: int | None = None  # for children: index into the parents list
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Piece:
    text: str
    tokens: int
    heading: str | None
    line_start: int | None
    line_end: int | None
    is_table: bool = False
    atomic: bool = False  # do not merge with neighbours (whole table / row group)


def _table_row_groups(block: dict[str, Any], count: TokenCounter, target: int) -> list[str]:
    """'column: value' row groups for typed tables; header names repeated in every group."""
    out: list[str] = []
    for t in block.get("tables") or []:
        cols = [c for c in t["columns"] if c != "is_total_row"]
        rows = block["rows"][t["first_data_row"] :]
        caption = " | ".join(t.get("caption") or [])
        group: list[str] = []
        size = count(caption) if caption else 0
        for row in rows:
            if not any(c.strip() for c in row):
                break
            cells = t.get("cells") or range(len(row))
            values = [row[j] if j < len(row) else "" for j in cells]
            line = " | ".join(
                f"{c}: {v}" for c, v in zip(cols, values, strict=False) if str(v).strip()
            )
            n = count(line)
            if group and size + n > target:
                out.append("\n".join(([caption] if caption else []) + group))
                group, size = [], (count(caption) if caption else 0)
            group.append(line)
            size += n
        if group:
            out.append("\n".join(([caption] if caption else []) + group))
    return out


def _markdown_table_parts(
    rows: list[list[str]], header_rows: int, count: TokenCounter, target: int
) -> list[str]:
    whole = table_markdown(rows, header_rows)
    if count(whole) <= target or len(rows) <= header_rows + 1:
        return [whole]
    h = max(1, header_rows)
    parts: list[str] = []
    cur: list[list[str]] = []
    for row in rows[h:]:
        candidate = table_markdown(rows[:h] + cur + [row], h)
        if cur and count(candidate) > target:
            parts.append(table_markdown(rows[:h] + cur, h))
            cur = []
        cur.append(row)
    if cur:
        parts.append(table_markdown(rows[:h] + cur, h))
    return parts


def _pieces(unit: dict[str, Any], count: TokenCounter, target: int) -> list[_Piece]:
    pieces: list[_Piece] = []
    heading = unit.get("heading_path")
    pending_heading: str | None = None
    for b in unit["blocks"]:
        kind = b.get("kind")
        ls, le = b.get("line_start"), b.get("line_end")
        if kind == "heading":
            pending_heading = b.get("text", "").strip()
            continue
        texts: list[tuple[str, bool, bool]] = []  # (text, is_table, atomic)
        if kind in ("table", "chart") and b.get("rows"):
            if b.get("tables"):
                texts += [(t, True, True) for t in _table_row_groups(b, count, target)]
            else:
                parts = _markdown_table_parts(
                    b["rows"], int(b.get("header_rows") or 1), count, target
                )
                title = (b.get("text") or "").strip()
                texts += [((title + "\n" + p).strip(), True, True) for p in parts]
        elif b.get("text"):
            for s in split_sentences(b["text"]):
                texts.append((s, False, False))
        for i, (text, is_table, atomic) in enumerate(texts):
            if pending_heading and i == 0:
                text = f"{pending_heading}\n{text}"
                pending_heading = None
            pieces.append(_Piece(text, count(text), heading, ls, le, is_table, atomic))
    if pending_heading:  # a heading with no content after it in this unit
        pieces.append(_Piece(pending_heading, count(pending_heading), heading, None, None))
    return pieces


def _hard_split(piece: _Piece, count: TokenCounter, target: int) -> list[_Piece]:
    words = piece.text.split(" ")
    out, cur = [], []
    for w in words:
        cur.append(w)
        if count(" ".join(cur)) > target:
            cur.pop()
            if cur:
                out.append(" ".join(cur))
            cur = [w]
    if cur:
        out.append(" ".join(cur))
    return [
        _Piece(t, count(t), piece.heading, piece.line_start, piece.line_end, piece.is_table, True)
        for t in out
    ]


def _range(pieces: list[_Piece]) -> tuple[int | None, int | None]:
    starts = [p.line_start for p in pieces if p.line_start]
    ends = [p.line_end for p in pieces if p.line_end]
    return (min(starts) if starts else None, max(ends) if ends else None)


def chunk_unit(
    unit: dict[str, Any], count: TokenCounter, *, target: int, overlap: int, parent_tokens: int
) -> list[ChunkDraft]:
    """Parents then children for one unit. ``unit`` has keys blocks, heading_path."""
    pieces: list[_Piece] = []
    for p in _pieces(unit, count, target):
        pieces += _hard_split(p, count, target) if p.tokens > target else [p]
    if not pieces:
        return []
    groups: list[list[_Piece]] = []
    cur: list[_Piece] = []
    size = 0
    for p in pieces:
        if cur and (p.atomic or cur[-1].atomic or size + p.tokens > target):
            groups.append(cur)
            keep = [] if (p.atomic or cur[-1].atomic) else cur[-overlap:] if overlap else []
            cur = list(keep)
            size = sum(x.tokens for x in cur)
        cur.append(p)
        size += p.tokens
    if cur:
        groups.append(cur)

    parents: list[ChunkDraft] = []
    children: list[ChunkDraft] = []
    p_size = 0
    for g in groups:
        text = "\n".join(x.text for x in g)
        tokens = count(text)
        if not parents or p_size + tokens > parent_tokens:
            parents.append(ChunkDraft("parent", "", 0, unit.get("heading_path")))
            p_size = 0
        parent = parents[-1]
        parent.text = (parent.text + "\n" + text).strip() if parent.text else text
        p_size += tokens
        ls, le = _range(g)
        children.append(
            ChunkDraft(
                "child",
                text,
                tokens,
                g[0].heading or unit.get("heading_path"),
                ls,
                le,
                any(x.is_table for x in g),
                detect_language(text),
                len(parents) - 1,
            )
        )
    for parent in parents:
        parent.tokens = count(parent.text)
        parent.language = detect_language(parent.text)
        kids = [c for c in children if c.parent_index == parents.index(parent)]
        parent.line_start = min((c.line_start for c in kids if c.line_start), default=None)
        parent.line_end = max((c.line_end for c in kids if c.line_end), default=None)
        parent.is_table = all(c.is_table for c in kids)
    return parents + children
