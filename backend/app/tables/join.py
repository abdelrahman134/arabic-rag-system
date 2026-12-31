"""Tables that continue on the next page (PDF, scans): find them, and give every part its header.

A part belongs to the table before it when nothing but page furniture stands between them, both
have the same columns at the same place, and its first row is either the header again or a row
like the ones above it. Its rows then get the header of the first part.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from app.tables.extract import _body_profile, _norm, cell_kind, detect_tables

#: Page headers, footers and notes: at most this many characters.
FURNITURE_CHARS = 90
#: Left and right edges of the two parts may differ by this share of the page's table width.
EDGE_SHARE = 0.08
#: A header is repeated only when it is a header, not a text column read as a table.
HEADER_CELL_CHARS = 80
#: Two header cells are the same words when their letters agree this much.
HEADER_ALIKE = 0.6


@dataclass
class Chain:
    """One table: (index of the unit, block) of every part, in order."""

    parts: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    header: list[list[str]] = field(default_factory=list)  # with the title rows above it
    header_rows: int = 1

    def grid(self) -> list[list[str]]:
        """All rows under one header."""
        h = len(self.header)
        return self.header + [r for _, b in self.parts for r in b["rows"][h:]]


def _is_table(b: dict[str, Any]) -> bool:
    return bool(b.get("kind") == "table" and b.get("rows"))


def _furniture(b: dict[str, Any], *, after: bool) -> bool:
    kind = str(b.get("kind"))
    if kind in ("footnote", "page_header", "page_footer") or (after and kind == "caption"):
        return True
    return kind == "paragraph" and len(str(b.get("text") or "")) <= FURNITURE_CHARS


def _last(blocks: list[dict[str, Any]]) -> dict[str, Any] | None:
    b: dict[str, Any]
    for b in reversed(blocks):
        if _is_table(b):
            return b
        if not _furniture(b, after=True):
            return None
    return None


def _first(blocks: list[dict[str, Any]]) -> dict[str, Any] | None:
    for b in blocks:
        if _is_table(b):
            return b
        if not _furniture(b, after=False):
            return None
    return None


def _same_place(a: dict[str, Any], b: dict[str, Any]) -> bool:
    x, y = a.get("bbox"), b.get("bbox")
    if not x or not y:
        return True
    slack = EDGE_SHARE * max(x[2] - x[0], y[2] - y[0])
    return bool(abs(x[0] - y[0]) <= slack and abs(x[2] - y[2]) <= slack)


def _same_rows(a: list[list[str]], b: list[list[str]]) -> bool:
    """The header again: the same cells, or nearly (a word less, broken letters of the file)."""

    def key(rows: list[list[str]]) -> list[str]:
        return ["".join(_norm(c).lower().split()) for r in rows for c in r]

    x, y = key(a), key(b)
    if len(x) != len(y):
        return False
    filled = [(p, q) for p, q in zip(x, y, strict=True) if p or q]
    same = sum(p == q for p, q in filled)
    return 2 * same > len(filled) and all(
        SequenceMatcher(None, p, q, autojunk=False).ratio() >= HEADER_ALIKE for p, q in filled
    )


def _like_body(row: list[str], profile: list[str]) -> bool:
    """The row fits under the columns: numbers and dates where the rows above have them."""
    typed = [j for j, k in enumerate(profile) if k in ("number", "date")]
    filled = [j for j in typed if j < len(row) and row[j].strip()]
    if not typed:
        return True  # words only: place and neighbours decide
    return bool(filled) and all(cell_kind(row[j]) != "text" for j in filled)


def join_pages(units: list[tuple[int | None, bool, list[dict[str, Any]]]]) -> list[Chain]:
    """Tables over several pages. ``units``: (page, readable, blocks) in reading order.

    The rows of every later part are changed in place: they start with the header.
    """
    chains: list[Chain] = []
    open_chain: Chain | None = None
    for i in range(1, len(units)):
        (page_a, ok_a, blocks_a), (page_b, ok_b, blocks_b) = units[i - 1], units[i]
        a, b = _last(blocks_a), _first(blocks_b)
        follows = page_a is not None and page_b == page_a + 1 and ok_a and ok_b
        if not follows or a is None or b is None:
            open_chain = None
            continue
        if open_chain is not None and open_chain.parts[-1][1] is a:
            header, header_rows = open_chain.header, open_chain.header_rows
        else:
            open_chain = None
            found, _ = detect_tables(a["rows"], header_rows_hint=int(a.get("header_rows") or 0))
            n = found[0].first_data_row if len(found) == 1 else 0
            header = [list(r) for r in a["rows"][:n]]
            header_rows = len(found[0].header_rows) if n else 0
        width = len(a["rows"][0])
        usable = (
            header_rows > 0
            and len(b["rows"][0]) == width
            and max(len(c) for r in header for c in r) <= HEADER_CELL_CHARS
            and _same_place(a, b)
        )
        if not usable:
            open_chain = None
            continue
        h = len(header)
        if not _same_rows(b["rows"][:h], header):
            body = a["rows"][h:]
            if not body or not _like_body(b["rows"][0], _body_profile(body)):
                open_chain = None  # a table of its own
                continue
            b["rows"] = [list(r) for r in header] + b["rows"]
        else:
            b["rows"][:h] = [list(r) for r in header]
        if len(b["rows"]) <= h:
            open_chain = None
            continue
        b["header_rows"] = header_rows
        if open_chain is None:
            open_chain = Chain([(i - 1, a)], header, header_rows)
            chains.append(open_chain)
        open_chain.parts.append((i, b))
    return chains
