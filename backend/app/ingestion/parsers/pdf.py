"""PDF parser: Docling layout + tables over a selectable text-layer backend.

* Encrypted / corrupted files fail early with a clear reason (pdfium error codes).
* One unit per page. Running headers/footers are excluded (Docling puts them in the
  furniture layer). The heading path carries across pages.
* Pages are rendered to PNG (for OCR fallback and the preview UI).
* Backend: ``pypdfium2`` (default: keeps Arabic lam-alef ligatures and table cell order
  in our tests) or ``docling_parse``. The other backend and raw pdfium text are the second
  extractors used by the quality stage.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import pypdfium2 as pdfium
from PIL import Image

from app.ingestion.model import Block, ParsedDocument, ParsedUnit
from app.ingestion.pipeline import IngestionError

_AR_LETTER = re.compile("[\u0621-\u064a]")
_LATIN_LETTER = re.compile("[A-Za-z]")

ImageSink = Callable[[bytes, str], str]
Backend = Literal["pypdfium2", "docling_parse"]
_TEXT_LAYER_MIN_CHARS = 20
_PDFIUM_ERR = {
    2: "file not found or could not be opened",
    3: "corrupted or not a PDF",
    4: "password-protected PDF (no password provided)",
    5: "unsupported security scheme",
    6: "page error",
}


def open_pdf(path: Path) -> pdfium.PdfDocument:
    """Open with pdfium, translating failures into user-explainable reasons."""
    try:
        return pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as exc:
        code = getattr(exc, "err_code", None)
        reason = _PDFIUM_ERR.get(code or -1, f"unreadable PDF ({exc})")
        raise IngestionError(reason) from exc


def pdfium_page_texts(path: Path) -> list[str]:
    """Raw pdfium text per page (a second extractor)."""
    pdf = open_pdf(path)
    try:
        return [page.get_textpage().get_text_range() for page in pdf]
    finally:
        pdf.close()


def render_page(path: Path, page: int, dpi: int) -> Image.Image:
    """One page (1-based) as an RGB image."""
    pdf = open_pdf(path)
    try:
        return pdf[page - 1].render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        pdf.close()


def render_pages(path: Path, dpi: int, sink: ImageSink) -> list[str]:
    """Render every page to PNG through the image sink; returns storage keys."""
    pdf = open_pdf(path)
    keys = []
    try:
        for page in pdf:
            img = page.render(scale=dpi / 72).to_pil()
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            keys.append(sink(buf.getvalue(), ".png"))
    finally:
        pdf.close()
    return keys


@lru_cache(maxsize=4)
def _converter(backend: Backend, artifacts: str) -> Any:
    from docling.backend.docling_parse_backend import DoclingParseDocumentBackend
    from docling.backend.pypdfium2_backend import PyPdfiumDocumentBackend
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    opts = PdfPipelineOptions(artifacts_path=Path(artifacts), do_ocr=False, do_table_structure=True)
    cls = PyPdfiumDocumentBackend if backend == "pypdfium2" else DoclingParseDocumentBackend
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts, backend=cls)}
    )


def rtl_columns(rows: list[list[str]]) -> list[list[str]]:
    """Logical column order for right-to-left tables.

    Docling returns cells in visual left-to-right order. In an Arabic table the first
    logical column is the rightmost one, so rows are reversed when the table is mostly
    Arabic (same rule as slide shape ordering).
    """
    text = " ".join(c for r in rows for c in r)
    if len(_AR_LETTER.findall(text)) > len(_LATIN_LETTER.findall(text)):
        return [list(reversed(r)) for r in rows]
    return rows


def rtl_reading_order(blocks: list[Block], page_width: float) -> list[Block]:
    """Right-to-left column order for multi-column Arabic pages.

    Docling orders side-by-side columns left to right. On an RTL page the right column is
    read first. Blocks are split into bands at full-width blocks (titles, wide tables);
    inside a band, blocks are grouped into columns by horizontal overlap, columns are read
    right to left and blocks top to bottom. Bands with a single column keep Docling's order.
    Blocks without a bounding box keep their position relative to the band they follow.
    """
    if page_width <= 0 or len(blocks) < 2:
        return blocks
    out: list[Block] = []
    band: list[Block] = []

    def flush() -> None:
        boxed = [b for b in band if b.bbox]
        columns: list[list[Block]] = []
        for b in sorted(boxed, key=lambda b: -(b.bbox[0] + b.bbox[2]) if b.bbox else 0):
            assert b.bbox is not None
            for col in columns:
                c0 = min(x.bbox[0] for x in col if x.bbox)
                c1 = max(x.bbox[2] for x in col if x.bbox)
                if min(c1, b.bbox[2]) - max(c0, b.bbox[0]) > 0:
                    col.append(b)
                    break
            else:
                columns.append([b])
        if len(columns) < 2:
            out.extend(band)
        else:
            for col in columns:  # already right-to-left by x centre
                out.extend(sorted(col, key=lambda x: x.bbox[1] if x.bbox else 0))
            out.extend(b for b in band if not b.bbox)
        band.clear()

    for b in blocks:
        if b.bbox and (b.bbox[2] - b.bbox[0]) > 0.6 * page_width:
            flush()
            out.append(b)
        else:
            band.append(b)
    flush()
    return out


def _is_rtl(blocks: list[Block]) -> bool:
    text = " ".join(b.text or " ".join(c for r in (b.rows or []) for c in r) for b in blocks)
    return len(_AR_LETTER.findall(text)) > len(_LATIN_LETTER.findall(text))


def _table_rows(item: Any) -> tuple[list[list[str]], int]:
    grid = item.data.grid
    rows = rtl_columns([[(c.text or "").strip() for c in row] for row in grid])
    header = 0
    for row in grid:
        if row and all(getattr(c, "column_header", False) for c in row):
            header += 1
        else:
            break
    return rows, max(header, 1)


def parse_pdf(
    path: Path, *, backend: Backend, artifacts: Path, dpi: int, image_sink: ImageSink | None
) -> ParsedDocument:
    """Parse a PDF into page units with Docling (OCR disabled: our fallback chain owns OCR)."""
    pdf = open_pdf(path)
    n_pages = len(pdf)
    chars = [page.get_textpage().count_chars() for page in pdf]
    sizes = [tuple(float(x) for x in page.get_size()) for page in pdf]  # (w, h) in points
    pdf.close()
    if n_pages == 0:
        raise IngestionError("PDF has no pages")
    try:
        result = _converter(backend, str(artifacts.resolve())).convert(
            str(path), raises_on_error=False
        )
    except Exception as exc:  # Docling failures are reported, not hidden
        raise IngestionError(f"PDF layout analysis failed: {type(exc).__name__}: {exc}") from exc
    doc = result.document
    units = [
        ParsedUnit(
            kind="page",
            page=i + 1,
            has_text_layer=chars[i] >= _TEXT_LAYER_MIN_CHARS,
            flags={
                "text_layer_chars": chars[i],
                "page_w_pt": sizes[i][0],
                "page_h_pt": sizes[i][1],
            },
        )
        for i in range(n_pages)
    ]
    stack: list[str] = []
    from docling_core.types.doc.labels import DocItemLabel

    last_page = 0
    for item, _level in doc.iterate_items():
        if not getattr(item, "prov", None):
            continue
        prov = item.prov[0]
        page_no = int(prov.page_no)
        if not 1 <= page_no <= n_pages:
            continue
        unit = units[page_no - 1]
        if page_no != last_page:
            unit.heading_path = " > ".join(stack) or None
            last_page = page_no
        b = prov.bbox
        if b is not None:
            b = b.to_top_left_origin(page_height=sizes[page_no - 1][1])  # crop-friendly
        bbox = (float(b.l), float(b.t), float(b.r), float(b.b)) if b is not None else None
        label = item.label
        if label in (DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER):
            level = 1 if label == DocItemLabel.TITLE else int(getattr(item, "level", 1) or 1) + 1
            stack = [*stack[: level - 1], item.text.strip()]
            if unit.heading_path is None or not unit.blocks:
                unit.heading_path = " > ".join(stack)
            unit.blocks.append(Block(kind="heading", text=item.text, level=level, bbox=bbox))
        elif label == DocItemLabel.TABLE:
            rows, hdr = _table_rows(item)
            unit.blocks.append(Block(kind="table", rows=rows, header_rows=hdr, bbox=bbox))
        elif label == DocItemLabel.PICTURE:
            unit.blocks.append(Block(kind="image", bbox=bbox))
            unit.flags["has_images"] = True
        elif label == DocItemLabel.LIST_ITEM:
            unit.blocks.append(Block(kind="list_item", text=item.text, bbox=bbox))
        elif label == DocItemLabel.FOOTNOTE:
            unit.blocks.append(Block(kind="footnote", text=item.text, bbox=bbox))
        elif label == DocItemLabel.CAPTION:
            unit.blocks.append(Block(kind="caption", text=item.text, bbox=bbox))
        elif hasattr(item, "text") and item.text and item.text.strip():
            unit.blocks.append(Block(kind="paragraph", text=item.text, bbox=bbox))
    for u in units:
        if _is_rtl(u.blocks):
            u.blocks = rtl_reading_order(u.blocks, float(u.flags["page_w_pt"]))
    if image_sink is not None:
        for u, key in zip(units, render_pages(path, dpi, image_sink), strict=True):
            u.page_image_key = key
    meta = {"pages": n_pages, "pdf_backend": backend, "docling_status": str(result.status)}
    return ParsedDocument(units=units, metadata=meta, engine=f"docling+{backend}")
