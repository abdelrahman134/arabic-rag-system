"""Text-family parsers: .txt/.log, .md, .html, .json, .xml, .csv/.tsv (CLAUDE.md §5.1 9c).

All decode with :func:`decode_text` (BOM, UTF-8, Windows-1256 vs ISO-8859-6 scoring) and
keep 1-based line ranges on blocks so plain-text answers can cite lines.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from lxml import etree

from app.ingestion.model import Block, ParsedDocument, ParsedUnit
from app.ingestion.text_encoding import Decoded, decode_text

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_MD_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}")
_HTML_DROP = (
    "script",
    "style",
    "noscript",
    "template",
    "nav",
    "header",
    "footer",
    "iframe",
    "svg",
    "form",
)


def _meta(d: Decoded) -> dict[str, Any]:
    return {
        "encoding": d.encoding,
        "encoding_method": d.method,
        "encoding_confidence": round(d.confidence, 3),
    }


def parse_plain(path: Path, max_lines: int = 40) -> ParsedDocument:
    """.txt / .log: paragraphs split on blank lines (long runs split every ``max_lines``)."""
    d = decode_text(path.read_bytes())
    lines = d.text.split("\n")
    unit = ParsedUnit(kind="text", line_start=1, line_end=len(lines))
    start: int | None = None
    for i, line in enumerate([*lines, ""], start=1):
        if line.strip() and start is None:
            start = i
        boundary = not line.strip() or (start is not None and i - start >= max_lines)
        if start is not None and boundary:
            end = i - 1 if not line.strip() else i
            text = "\n".join(lines[start - 1 : end]).strip()
            if text:
                unit.blocks.append(
                    Block(kind="paragraph", text=text, line_start=start, line_end=end)
                )
            start = None if not line.strip() else i + 1
    return ParsedDocument(units=[unit], metadata=_meta(d), engine="text")


def parse_markdown(path: Path) -> ParsedDocument:
    """Markdown: headings define sections; pipe tables become table blocks."""
    d = decode_text(path.read_bytes())
    lines = d.text.split("\n")
    units = [ParsedUnit(kind="section", heading_path=None, line_start=1)]
    stack: list[str] = []
    i = 0
    para: list[tuple[int, str]] = []

    def flush() -> None:
        if para:
            units[-1].blocks.append(
                Block(
                    kind="paragraph",
                    text="\n".join(t for _, t in para),
                    line_start=para[0][0],
                    line_end=para[-1][0],
                )
            )
            para.clear()

    while i < len(lines):
        n, line = i + 1, lines[i]
        m = _MD_HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            stack = [*stack[: level - 1], m.group(2)]
            units[-1].line_end = n - 1
            units.append(ParsedUnit(kind="section", heading_path=" > ".join(stack), line_start=n))
            units[-1].blocks.append(
                Block(kind="heading", text=m.group(2), level=level, line_start=n, line_end=n)
            )
        elif (
            line.strip().startswith("|")
            and i + 1 < len(lines)
            and _MD_TABLE_SEP.match(lines[i + 1])
        ):
            flush()
            rows, j = [], i
            while j < len(lines) and lines[j].strip().startswith("|"):
                if not _MD_TABLE_SEP.match(lines[j]):
                    rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            units[-1].blocks.append(Block(kind="table", rows=rows, line_start=n, line_end=j))
            i = j
            continue
        elif line.strip():
            para.append((n, line))
        else:
            flush()
        i += 1
    flush()
    units[-1].line_end = len(lines)
    return ParsedDocument(
        units=[u for u in units if u.blocks], metadata=_meta(d), engine="markdown"
    )


def parse_html(path: Path) -> ParsedDocument:
    """HTML: drop scripts/styles/navigation; headings define sections; tables kept."""
    d = decode_text(path.read_bytes())
    soup = BeautifulSoup(d.text, "lxml")
    title = soup.title.get_text(strip=True) if soup.title else None
    for tag in soup(_HTML_DROP):
        tag.decompose()
    units = [ParsedUnit(kind="section", heading_path=None)]
    stack: list[str] = []
    body = soup.body or soup
    for el in body.find_all(
        ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "table", "pre", "blockquote", "dd", "dt"]
    ):
        if el.find_parent(["table"]) is not None and el.name != "table":
            continue  # table content handled by its table
        if el.name in ("li", "p") and el.find_parent(["li"]) is not None and el.name == "p":
            continue
        if el.name.startswith("h") and len(el.name) == 2:
            level = int(el.name[1])
            text = el.get_text(" ", strip=True)
            if not text:
                continue
            stack = [*stack[: level - 1], text]
            units.append(ParsedUnit(kind="section", heading_path=" > ".join(stack)))
            units[-1].blocks.append(Block(kind="heading", text=text, level=level))
        elif el.name == "table":
            rows = [
                [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                for tr in el.find_all("tr")
            ]
            rows = [r for r in rows if any(r)]
            if rows:
                units[-1].blocks.append(Block(kind="table", rows=rows))
        else:
            text = el.get_text(" ", strip=True)
            if text:
                kind = "list_item" if el.name == "li" else "paragraph"
                units[-1].blocks.append(Block(kind=kind, text=text))
    return ParsedDocument(
        units=[u for u in units if u.blocks], metadata={**_meta(d), "title": title}, engine="html"
    )


def _uniform_records(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) >= 2
        and all(isinstance(x, dict) for x in value)
        and len({tuple(sorted(x)) for x in value}) == 1
        and all(not isinstance(v, (dict, list)) for x in value for v in x.values())
    )


def _flatten_json(value: Any, path: str, lines: list[str], tables: list[tuple[str, Any]]) -> None:
    if _uniform_records(value):
        tables.append((path or "(root)", value))
    elif isinstance(value, dict):
        for k, v in value.items():
            _flatten_json(v, f"{path}.{k}" if path else str(k), lines, tables)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _flatten_json(v, f"{path}[{i}]", lines, tables)
    else:
        lines.append(f"{path}: {value}")


def parse_json(path: Path) -> ParsedDocument:
    """JSON: key-path lines; arrays of uniform records become tables."""
    d = decode_text(path.read_bytes())
    try:
        data = json.loads(d.text)
    except json.JSONDecodeError as exc:
        doc = parse_plain(path)
        doc.warnings.append(f"invalid JSON ({exc}); parsed as plain text")
        return doc
    lines: list[str] = []
    tables: list[tuple[str, Any]] = []
    _flatten_json(data, "", lines, tables)
    unit = ParsedUnit(kind="text")
    if lines:
        unit.blocks.append(Block(kind="paragraph", text="\n".join(lines)))
    for name, records in tables:
        keys = list(records[0])
        unit.blocks.append(Block(kind="caption", text=name))
        unit.blocks.append(
            Block(kind="table", rows=[keys, *[[str(r[k]) for k in keys] for r in records]])
        )
    return ParsedDocument(units=[unit], metadata=_meta(d), engine="json")


def _xml_table(children: list[etree._Element]) -> list[list[str]] | None:
    if len(children) < 2 or len({c.tag for c in children}) != 1:
        return None
    shapes = {tuple(sorted([*(x.tag for x in c), *c.attrib])) for c in children}
    if len(shapes) != 1 or any(len(x) for c in children for x in c):
        return None
    cols = [*children[0].attrib, *[etree.QName(x).localname for x in children[0]]]
    rows = [cols]
    for c in children:
        rows.append(
            [*(c.get(a, "") for a in children[0].attrib), *((x.text or "").strip() for x in c)]
        )
    return rows


def _flatten_xml(
    el: etree._Element, path: str, lines: list[str], tables: list[tuple[str, list[list[str]]]]
) -> None:
    name = etree.QName(el).localname
    here = f"{path}.{name}" if path else name
    for k, v in el.attrib.items():
        lines.append(f"{here}@{etree.QName(k).localname}: {v}")
    kids = [c for c in el if isinstance(c.tag, str)]
    if (table := _xml_table(kids)) is not None:
        tables.append((here, table))
        return
    text = (el.text or "").strip()
    if text and not kids:
        lines.append(f"{here}: {text}")
    for c in kids:
        _flatten_xml(c, here, lines, tables)


def parse_xml(path: Path) -> ParsedDocument:
    """XML: key-path lines (attributes as @name); repeated uniform elements become tables."""
    data = path.read_bytes()
    try:
        root = etree.fromstring(
            data, parser=etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        )
    except etree.XMLSyntaxError as exc:
        doc = parse_plain(path)
        doc.warnings.append(f"invalid XML ({exc}); parsed as plain text")
        return doc
    lines: list[str] = []
    tables: list[tuple[str, list[list[str]]]] = []
    _flatten_xml(root, "", lines, tables)
    unit = ParsedUnit(kind="text")
    if lines:
        unit.blocks.append(Block(kind="paragraph", text="\n".join(lines)))
    for name, rows in tables:
        unit.blocks += [Block(kind="caption", text=name), Block(kind="table", rows=rows)]
    return ParsedDocument(units=[unit], metadata={"encoding": "xml-declared"}, engine="xml")


def parse_delimited(path: Path) -> ParsedDocument:
    """CSV/TSV: treated like a spreadsheet sheet (sheet name = file stem)."""
    d = decode_text(path.read_bytes())
    sample = d.text[:20000]
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with contextlib.suppress(csv.Error):
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    rows = [r for r in csv.reader(io.StringIO(d.text), delimiter=delimiter) if any(r)]
    unit = ParsedUnit(kind="sheet", sheet=path.stem, heading_path=path.stem)
    if rows:
        unit.blocks.append(Block(kind="table", rows=rows, header_rows=0))
    return ParsedDocument(units=[unit], metadata={**_meta(d), "delimiter": delimiter}, engine="csv")
