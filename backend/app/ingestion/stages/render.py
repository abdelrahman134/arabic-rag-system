"""Render stage: page images for Office documents, and chunk -> page mapping.

Word (.docx/.doc/.odt/.rtf) and presentation (.pptx/.ppt/.odp) files are converted to PDF
with LibreOffice (Word: tracked changes accepted first, as for parsing), every page is
rendered to PNG, and the page's text lines are stored with their boxes. Each chunk is then
mapped to the page that contains most of its words, with the indexes of the lines that
belong to it, so a citation opens the page image with the passage highlighted.

A chunk that cannot be mapped keeps ``render_page = NULL`` and its citation falls back to
the extracted-text view. Rendering problems never fail the version: they are recorded as a
warning on the version and the citations use the text view.
"""

from __future__ import annotations

import io
import logging
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, update

from app.core.arabic import search_tokens
from app.db.models import Chunk, PageRender
from app.ingestion.convert import (
    LEGACY_TARGETS,
    docx_to_pdf_accepted,
    libreoffice_convert,
    normalise_legacy,
)
from app.ingestion.parsers.pdf import open_pdf
from app.ingestion.pipeline import IngestionError, StageContext
from app.services.storage import derived_prefix

logger = logging.getLogger(__name__)

WORD = {"docx", "doc", "odt", "rtf", "docm"}
SLIDES = {"pptx", "ppt", "odp", "pptm"}
RENDERED = WORD | SLIDES
MIN_TOKENS = 3  # shorter chunks are too ambiguous to place
PAGE_SHARE = 0.5  # share of a chunk's words that must be on the chosen page
LINE_SHARE = 0.6  # share of a line's words that must be in the chunk to highlight it


@dataclass
class RenderedPage:
    """One rendered page: lines with boxes (points, top-left origin)."""

    page_no: int
    width: float
    height: float
    lines: list[dict[str, Any]]


def _tokens(text: str) -> set[str]:
    return set(search_tokens(text))


def _has(tokens: set[str], t: str) -> bool:
    # pdfium returns some right-to-left words reversed (visual order)
    return t in tokens or t[::-1] in tokens


def map_chunk(text: str, pages: Sequence[RenderedPage]) -> tuple[int, list[int]] | None:
    """(page number, highlighted line indexes) for a chunk, or None when not placeable."""
    words = search_tokens(text)
    if len(set(words)) < MIN_TOKENS:
        return None
    wanted = set(words)
    best: tuple[float, RenderedPage] | None = None
    for p in pages:
        toks = set().union(*(_tokens(line["text"]) for line in p.lines)) if p.lines else set()
        share = sum(_has(toks, t) for t in wanted) / len(wanted)
        if best is None or share > best[0]:
            best = (share, p)
    if best is None or best[0] < PAGE_SHARE:
        return None
    page = best[1]
    hits = []
    for i, line in enumerate(page.lines):
        lt = _tokens(line["text"])
        if lt and sum(_has(wanted, t) for t in lt) / len(lt) >= LINE_SHARE:
            hits.append(i)
    return page.page_no, hits


def pdf_pages(pdf_path: Path) -> list[RenderedPage]:
    """Text lines with boxes for every page (pdfium text rectangles, merged per line)."""
    pdf = open_pdf(pdf_path)
    out = []
    try:
        for n, page in enumerate(pdf, start=1):
            w, h = (float(x) for x in page.get_size())
            tp = page.get_textpage()
            rects = []
            for i in range(tp.count_rects()):
                left, bottom, right, top = tp.get_rect(i)
                text = tp.get_text_bounded(left, bottom, right, top).strip()
                if text:
                    rects.append([left, h - top, right, h - bottom, text])
            lines: list[list[Any]] = []
            for r in sorted(rects, key=lambda x: (round(x[1]), x[0])):
                last = lines[-1] if lines else None
                # same line: vertical ranges overlap by more than half the height
                if last and min(last[3], r[3]) - max(last[1], r[1]) > 0.5 * (r[3] - r[1]):
                    last[0], last[1] = min(last[0], r[0]), min(last[1], r[1])
                    last[2], last[3] = max(last[2], r[2]), max(last[3], r[3])
                    last[4] = f"{last[4]} {r[4]}"
                else:
                    lines.append(list(r))
            out.append(
                RenderedPage(
                    n,
                    w,
                    h,
                    [{"text": ln[4], "bbox": [round(v, 1) for v in ln[:4]]} for ln in lines],
                )
            )
    finally:
        pdf.close()
    return out


def render_images(pdf_path: Path, dpi: int) -> list[bytes]:
    """PNG bytes per page."""
    pdf = open_pdf(pdf_path)
    try:
        images = []
        for page in pdf:
            buf = io.BytesIO()
            page.render(scale=dpi / 72).to_pil().save(buf, format="PNG", optimize=True)
            images.append(buf.getvalue())
        return images
    finally:
        pdf.close()


class RenderStage:
    """Office documents -> PDF -> page images + line boxes; chunks -> pages."""

    name = "render"

    def reset(self, ctx: StageContext) -> None:
        """Drop earlier renders and mappings of this version."""
        v = ctx.version
        ctx.session.execute(delete(PageRender).where(PageRender.version_id == v.id))
        ctx.session.execute(
            update(Chunk)
            .where(Chunk.version_id == v.id)
            .values(render_page=None, render_blocks=None)
        )
        ctx.storage.delete_prefix(f"{derived_prefix(v.id)}/renders")
        ctx.session.flush()

    def run(self, ctx: StageContext) -> None:
        """Render and map (Office formats only; other formats: nothing to do)."""
        v = ctx.version
        cfg = ctx.settings.parsing
        if not ctx.settings.render.office_enabled or v.file_type.lower() not in RENDERED:
            return
        meta = dict(v.file_metadata or {})
        try:
            with tempfile.TemporaryDirectory(prefix="render-") as tmp:
                pdf = self._to_pdf(
                    ctx.storage.local_path(v.storage_key),
                    v.file_type,
                    Path(tmp),
                    cfg.libreoffice_bin,
                    cfg.libreoffice_timeout_s,
                )
                pages = pdf_pages(pdf)
                images = render_images(pdf, ctx.settings.render.dpi)
        except IngestionError as exc:
            meta["render"] = {"status": "failed", "reason": str(exc)[:300]}
            v.file_metadata = meta
            ctx.stats["render_failed"] += 1
            logger.warning(
                "office render failed", extra={"version_id": str(v.id), "reason": str(exc)}
            )
            return
        for p, png in zip(pages, images, strict=True):
            key = ctx.storage.put_bytes(png, f"{derived_prefix(v.id)}/renders/{p.page_no}.png")
            ctx.session.add(
                PageRender(
                    version_id=v.id,
                    page_no=p.page_no,
                    image_key=key,
                    width_pt=p.width,
                    height_pt=p.height,
                    blocks=p.lines,
                )
            )
        chunks = ctx.session.scalars(select(Chunk).where(Chunk.version_id == v.id)).all()
        mapped = 0
        for c in chunks:
            placed = map_chunk(c.text, pages)
            if placed is None and c.slide and len(pages) == self._slide_count(chunks):
                placed = (c.slide, [])  # image-only slide: same slide, no line to box
            if placed is not None:
                c.render_page, c.render_blocks = placed
                mapped += 1
        meta["render"] = {
            "status": "ok",
            "pages": len(pages),
            "chunks": len(chunks),
            "mapped": mapped,
        }
        v.file_metadata = meta
        ctx.stats["rendered_pages"] += len(pages)
        ctx.stats["chunks_mapped"] += mapped
        ctx.stats["chunks_unmapped"] += len(chunks) - mapped
        ctx.session.flush()

    @staticmethod
    def _slide_count(chunks: Sequence[Chunk]) -> int:
        return max((c.slide or 0) for c in chunks) if chunks else 0

    @staticmethod
    def _to_pdf(src: Path, file_type: str, work: Path, binary: str, timeout_s: int) -> Path:
        ext = file_type.lower()
        if ext in ("docx", "docm"):
            return docx_to_pdf_accepted(src, work, binary=binary, timeout_s=timeout_s)
        if ext in LEGACY_TARGETS and ext in WORD:
            modern = normalise_legacy(src, work, binary=binary, timeout_s=timeout_s)
            return docx_to_pdf_accepted(modern, work / "m", binary=binary, timeout_s=timeout_s)
        return libreoffice_convert(src, "pdf", work / "pdf", binary=binary, timeout_s=timeout_s)
