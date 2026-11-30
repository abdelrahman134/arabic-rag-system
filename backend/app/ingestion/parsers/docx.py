"""Word (.docx) parser reading WordprocessingML directly.

Why not Docling for Word: Docling 2.154 drops footnotes (measured on the eval corpus,
D-016). Reading OOXML directly is lossless and lets us control:
* final text (tracked changes accepted: w:del / w:moveFrom skipped, w:ins kept),
* headings from styles (w:name "heading N" or outline level), else inferred from
  formatting (all-bold, larger size, numbering), else paragraph-based sections,
* text boxes (mc:AlternateContent: the Choice only, never both Choice and Fallback),
* footnotes/endnotes attached where referenced, tables with merged cells expanded,
* embedded images handed to the image sink for OCR, comments kept as metadata only.
Headers/footers are not read (they repeat on every page).
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from lxml import etree

from app.ingestion.model import Block, ParsedDocument, ParsedUnit

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "v": "urn:schemas-microsoft-com:vml",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
W = f"{{{NS['w']}}}"
SKIP_SUBTREES = {
    f"{W}del",
    f"{W}moveFrom",
    f"{W}instrText",
    f"{W}delText",
    f"{{{NS['mc']}}}Fallback",
    f"{W}txbxContent",
}
ImageSink = Callable[[bytes, str], str]
_NUMBERED = re.compile(r"^\s*(\d+(?:\.\d+)*)[.)\-]?\s+\S")
_MAX_HEADING_CHARS = 120
_SECTION_FALLBACK_CHARS = 2500


def _text(el: etree._Element) -> str:
    """Final visible text of an element, skipping deletions, field codes and text boxes."""
    out: list[str] = []

    def walk(node: etree._Element) -> None:
        for child in node:
            tag = child.tag
            if tag in SKIP_SUBTREES:
                continue
            if tag == f"{W}t":
                out.append(child.text or "")
            elif tag in (f"{W}tab", f"{W}ptab"):
                out.append(" ")
            elif tag in (f"{W}br", f"{W}cr"):
                out.append("\n")
            elif tag == f"{W}noBreakHyphen":
                out.append("-")
            else:
                walk(child)

    walk(el)
    return "".join(out)


class _Styles:
    def __init__(self, xml: bytes | None) -> None:
        self.heading: dict[str, int] = {}
        self.bold: set[str] = set()
        self.size: dict[str, float] = {}
        if not xml:
            return
        for st in etree.fromstring(xml).iter(f"{W}style"):
            sid = st.get(f"{W}styleId") or ""
            name_el = st.find("w:name", NS)
            name = (name_el.get(f"{W}val") if name_el is not None else "") or ""
            m = re.fullmatch(r"(?i)heading\s*(\d)", name.strip())
            lvl = st.find("w:pPr/w:outlineLvl", NS)
            if m:
                self.heading[sid] = int(m.group(1))
            elif name.strip().lower() == "title":
                self.heading[sid] = 1
            elif lvl is not None and (v := lvl.get(f"{W}val")) and v.isdigit() and int(v) < 9:
                self.heading[sid] = int(v) + 1
            if st.find("w:rPr/w:b", NS) is not None:
                self.bold.add(sid)
            sz = st.find("w:rPr/w:sz", NS)
            if sz is not None and (val := sz.get(f"{W}val")):
                self.size[sid] = float(val) / 2


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    p = PurePosixPath(part)
    rel_path = str(p.parent / "_rels" / f"{p.name}.rels")
    if rel_path not in z.namelist():
        return {}
    out = {}
    for r in etree.fromstring(z.read(rel_path)).iter(f"{{{NS['rel']}}}Relationship"):
        target = r.get("Target") or ""
        if r.get("TargetMode") != "External":
            target = str(PurePosixPath(p.parent, target)).replace("word/../", "")
        out[r.get("Id") or ""] = target
    return out


def _notes(z: zipfile.ZipFile, part: str, tag: str) -> dict[str, str]:
    if part not in z.namelist():
        return {}
    out = {}
    for n in etree.fromstring(z.read(part)).iter(f"{W}{tag}"):
        if n.get(f"{W}type") in ("separator", "continuationSeparator", "continuationNotice"):
            continue
        out[n.get(f"{W}id") or ""] = " ".join(_text(p).strip() for p in n.iter(f"{W}p")).strip()
    return out


def _para_props(p: etree._Element, styles: _Styles) -> tuple[str, int | None, bool, float | None]:
    sid_el = p.find("w:pPr/w:pStyle", NS)
    sid = sid_el.get(f"{W}val") if sid_el is not None else ""
    level = styles.heading.get(sid or "")
    lvl = p.find("w:pPr/w:outlineLvl", NS)
    if level is None and lvl is not None and (v := lvl.get(f"{W}val")) and v.isdigit():
        level = int(v) + 1 if int(v) < 9 else None
    runs = [
        r
        for r in p.iter(f"{W}r")
        if _text(r).strip() and not any(a.tag in SKIP_SUBTREES for a in r.iterancestors())
    ]
    bold = bool(runs) and all(
        r.find("w:rPr/w:b", NS) is not None or (sid in styles.bold) for r in runs
    )
    sizes = []
    for r in runs:
        sz = r.find("w:rPr/w:sz", NS)
        if sz is not None and (val := sz.get(f"{W}val")):
            sizes.append(float(val) / 2)
    size = max(sizes) if sizes else styles.size.get(sid or "")
    return sid or "", level, bold, size


def _table_rows(tbl: etree._Element) -> tuple[list[list[str]], int]:
    rows: list[list[str]] = []
    header_rows = 0
    above: dict[int, str] = {}
    for ri, tr in enumerate(tbl.findall("w:tr", NS)):
        row: list[str] = []
        col = 0
        for tc in tr.findall("w:tc", NS):
            text = " ".join(_text(p).strip() for p in tc.findall(".//w:p", NS)).strip()
            span_el = tc.find("w:tcPr/w:gridSpan", NS)
            span = int(span_el.get(f"{W}val") or 1) if span_el is not None else 1
            vmerge = tc.find("w:tcPr/w:vMerge", NS)
            if vmerge is not None and vmerge.get(f"{W}val") != "restart":
                text = above.get(col, text)  # continuation of a vertical merge
            for _ in range(span):
                row.append(text)
                above[col] = text
                col += 1
        if tr.find("w:trPr/w:tblHeader", NS) is not None and ri == header_rows:
            header_rows += 1
        rows.append(row)
    return rows, max(header_rows, 1)


def _textboxes(p: etree._Element) -> list[str]:
    boxes = []
    for tb in p.iter(f"{W}txbxContent"):
        if any(a.tag == f"{{{NS['mc']}}}Fallback" for a in tb.iterancestors()):
            continue  # VML fallback duplicates the DrawingML choice
        text = "\n".join(t for x in tb.findall(".//w:p", NS) if (t := _text(x).strip()))
        if text:
            boxes.append(text)
    return boxes


def _images(p: etree._Element, rels: dict[str, str]) -> Iterator[str]:
    for blip in p.iter(f"{{{NS['a']}}}blip"):
        if any(a.tag == f"{{{NS['mc']}}}Fallback" for a in blip.iterancestors()):
            continue
        rid = blip.get(f"{{{NS['r']}}}embed")
        if rid and rid in rels:
            yield rels[rid]
    for im in p.iter(f"{{{NS['v']}}}imagedata"):
        if any(a.tag == f"{{{NS['mc']}}}Fallback" for a in im.iterancestors()):
            continue
        rid = im.get(f"{{{NS['r']}}}id")
        if rid and rid in rels:
            yield rels[rid]


def _body_elements(body: etree._Element) -> Iterator[etree._Element]:
    """Paragraphs and tables in reading order, descending into content controls."""
    for child in body:
        if child.tag in (f"{W}p", f"{W}tbl"):
            yield child
        elif child.tag in (f"{W}sdt", f"{W}customXml"):
            content = child.find("w:sdtContent", NS)
            yield from _body_elements(content if content is not None else child)


def parse_docx(path: Path, image_sink: ImageSink | None = None) -> ParsedDocument:
    """Parse a .docx into section units."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        doc = etree.fromstring(z.read("word/document.xml"))
        styles = _Styles(z.read("word/styles.xml") if "word/styles.xml" in names else None)
        rels = _rels(z, "word/document.xml")
        footnotes = _notes(z, "word/footnotes.xml", "footnote")
        endnotes = _notes(z, "word/endnotes.xml", "endnote")
        comments = [
            {"author": c.get(f"{W}author"), "text": _text(c).strip()}
            for c in (
                etree.fromstring(z.read("word/comments.xml")).iter(f"{W}comment")
                if "word/comments.xml" in names
                else []
            )
        ]
        meta: dict[str, object] = {"comments": comments}
        if "docProps/core.xml" in names:
            core = etree.fromstring(z.read("docProps/core.xml"))
            for key, tag in (("title", "dc:title"), ("author", "dc:creator")):
                el = core.find(tag, NS)
                if el is not None and el.text:
                    meta[key] = el.text
        image_bytes = {n: z.read(n) for n in names if n.startswith("word/media/")}

        body = doc.find("w:body", NS)
        assert body is not None
        items: list[_Para | _Table] = []
        for el in _body_elements(body):
            if el.tag == f"{W}tbl":
                rows, header_rows = _table_rows(el)
                items.append(_Table(rows, header_rows))
                continue
            _sid, level, bold, size = _para_props(el, styles)
            notes = [
                footnotes.get(r.get(f"{W}id") or "", "") for r in el.iter(f"{W}footnoteReference")
            ]
            notes += [
                endnotes.get(r.get(f"{W}id") or "", "") for r in el.iter(f"{W}endnoteReference")
            ]
            items.append(
                _Para(
                    text=_text(el).strip(),
                    level=level,
                    bold=bold,
                    size=size,
                    is_list=el.find("w:pPr/w:numPr", NS) is not None,
                    boxes=_textboxes(el),
                    images=list(_images(el, rels)),
                    notes=[n for n in notes if n],
                )
            )

    paras = [i for i in items if isinstance(i, _Para)]
    styled = any(p.level for p in paras)
    inferred = False if styled else _infer_headings(paras)
    units = _sectionise(items, image_bytes, image_sink)
    if not styled and not inferred:
        units = _paragraph_sections(units)
    method = "styles" if styled else "inferred" if inferred else "paragraphs"
    return ParsedDocument(
        units=units, metadata={**meta, "heading_method": method}, engine="ooxml-docx"
    )


@dataclass
class _Para:
    text: str
    level: int | None
    bold: bool
    size: float | None
    is_list: bool
    boxes: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class _Table:
    rows: list[list[str]]
    header_rows: int


def _infer_headings(paras: list[_Para]) -> bool:
    """Mark short all-bold paragraphs as headings; level from size rank and numbering."""
    cands = [
        p
        for p in paras
        if p.bold
        and p.text
        and len(p.text) <= _MAX_HEADING_CHARS
        and not p.text.rstrip().endswith((".", "،", ":"))
    ]
    if not cands:
        return False
    sizes = sorted({c.size or 0.0 for c in cands}, reverse=True)
    for c in cands:
        rank = sizes.index(c.size or 0.0) + 1
        m = _NUMBERED.match(c.text)
        depth = m.group(1).count(".") + 1 if m else 0
        c.level = max(rank, depth + 1 if len(sizes) > 1 else depth or rank)
    return True


def _sectionise(
    items: list[_Para | _Table], images: dict[str, bytes], sink: ImageSink | None
) -> list[ParsedUnit]:
    units: list[ParsedUnit] = [ParsedUnit(kind="section", heading_path=None)]
    stack: list[str] = []
    for item in items:
        if isinstance(item, _Table):
            units[-1].blocks.append(
                Block(kind="table", rows=item.rows, header_rows=item.header_rows)
            )
            continue
        if item.level and item.text:
            stack = [*stack[: item.level - 1], item.text]
            units.append(ParsedUnit(kind="section", heading_path=" > ".join(stack)))
            units[-1].blocks.append(Block(kind="heading", text=item.text, level=item.level))
        elif item.text:
            units[-1].blocks.append(
                Block(kind="list_item" if item.is_list else "paragraph", text=item.text)
            )
        for box in item.boxes:
            units[-1].blocks.append(Block(kind="text_box", text=box))
        for target in item.images:
            data = images.get(target)
            if data is not None and sink is not None:
                key = sink(data, PurePosixPath(target).suffix.lower() or ".png")
                units[-1].blocks.append(Block(kind="image", image_key=key))
                units[-1].flags["has_images"] = True
        for note in item.notes:
            units[-1].blocks.append(Block(kind="footnote", text=note))
    return [u for u in units if u.blocks]


def _paragraph_sections(units: list[ParsedUnit]) -> list[ParsedUnit]:
    """No headings at all: group paragraphs into sections of bounded size."""
    blocks = [b for u in units for b in u.blocks]
    out: list[ParsedUnit] = []
    cur = ParsedUnit(kind="section", heading_path=None, flags={"paragraph_section": True})
    size = 0
    for b in blocks:
        n = len(b.text) + sum(len(" ".join(r)) for r in (b.rows or []))
        if cur.blocks and size + n > _SECTION_FALLBACK_CHARS:
            out.append(cur)
            cur = ParsedUnit(kind="section", heading_path=None, flags={"paragraph_section": True})
            size = 0
        cur.blocks.append(b)
        size += n
    if cur.blocks:
        out.append(cur)
    return out
