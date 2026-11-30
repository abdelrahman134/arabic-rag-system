"""PowerPoint (.pptx) parser: one unit per slide.

Includes title, text frames (reading order: top-to-bottom, then right-to-left on Arabic
slides / left-to-right otherwise), tables, chart data (categories x series as a table),
group shapes, pictures (handed to the image sink for OCR/vision) and speaker notes.
Docling 2.154 drops speaker notes and chart values (measured, D-016).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER

from app.ingestion.model import Block, ParsedDocument, ParsedUnit

ImageSink = Callable[[bytes, str], str]
_AR = re.compile("[\u0600-ۿ]")


def _is_title(shape: Any) -> bool:
    if not shape.is_placeholder:
        return False
    return shape.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)


def _ordered(shapes: Iterable[Any], rtl: bool) -> list[Any]:
    def key(s: Any) -> tuple[int, int]:
        top = int(s.top or 0) // 200_000  # ~0.2 inch bands so nearly-aligned shapes tie
        left = int(s.left or 0)
        return (top, -left if rtl else left)

    return sorted(shapes, key=key)


def _shape_blocks(shape: Any, rtl: bool, sink: ImageSink | None) -> list[Block]:
    blocks: list[Block] = []
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        for s in _ordered(shape.shapes, rtl):
            blocks += _shape_blocks(s, rtl, sink)
        return blocks
    if getattr(shape, "has_table", False) and shape.has_table:
        rows = [[c.text.strip() for c in r.cells] for r in shape.table.rows]
        blocks.append(Block(kind="table", rows=rows, header_rows=1))
    elif getattr(shape, "has_chart", False) and shape.has_chart:
        chart = shape.chart
        try:
            cats = [str(c) for c in chart.plots[0].categories]
            series = list(chart.series)
            rows = [["", *[s.name for s in series]]]
            for i, cat in enumerate(cats):
                rows.append([cat, *[_num(s.values[i]) for s in series]])
            title = chart.chart_title.text_frame.text if chart.has_title else ""
            blocks.append(Block(kind="chart", text=title, rows=rows, header_rows=1))
        except (IndexError, AttributeError, KeyError):
            blocks.append(Block(kind="chart", text="(chart without readable data)"))
    elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE and sink is not None:
        img = shape.image
        blocks.append(Block(kind="image", image_key=sink(img.blob, f".{img.ext}")))
    elif getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        for p in shape.text_frame.paragraphs:
            text = "".join(r.text for r in p.runs).strip() or p.text.strip()
            if text:
                blocks.append(Block(kind="list_item" if p.level > 0 else "paragraph", text=text))
    return blocks


def _num(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return "" if v is None else str(v)


def parse_pptx(path: Path, image_sink: ImageSink | None = None) -> ParsedDocument:
    """Parse a .pptx into slide units."""
    prs = Presentation(str(path))
    units: list[ParsedUnit] = []
    for n, slide in enumerate(prs.slides, start=1):
        shapes = list(slide.shapes)
        all_text = " ".join(
            s.text_frame.text
            for s in shapes
            if getattr(s, "has_text_frame", False) and s.has_text_frame
        )
        rtl = len(_AR.findall(all_text)) > len(re.findall("[A-Za-z]", all_text))
        title_shape = next((s for s in shapes if _is_title(s)), None)
        title = title_shape.text_frame.text.strip() if title_shape is not None else ""
        unit = ParsedUnit(kind="slide", slide=n, heading_path=title or None)
        if title:
            unit.blocks.append(Block(kind="heading", text=title, level=1))
        for s in _ordered([s for s in shapes if s is not title_shape], rtl):
            unit.blocks += _shape_blocks(s, rtl, image_sink)
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                unit.blocks.append(Block(kind="notes", text=notes))
        textual = [b for b in unit.blocks if b.kind not in ("image",) and (b.text or b.rows)]
        unit.has_text_layer = bool(textual)
        if any(b.kind == "image" for b in unit.blocks):
            unit.flags["has_images"] = True
        units.append(unit)
    cp = prs.core_properties
    meta = {"title": cp.title or None, "author": cp.author or None, "slides": len(units)}
    return ParsedDocument(units=units, metadata=meta, engine="python-pptx")
