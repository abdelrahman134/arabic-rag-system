"""Dispatch a stored file to the right parser (CLAUDE.md §5.1 steps 3-4, 9a-9d)."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.arabic import search_tokens
from app.core.settings import Settings
from app.ingestion.convert import LEGACY_TARGETS, docx_to_pdf_accepted, normalise_legacy
from app.ingestion.model import Block, ParsedDocument, ParsedUnit
from app.ingestion.parsers import text as text_parsers
from app.ingestion.parsers.docx import parse_docx
from app.ingestion.parsers.pdf import parse_pdf, pdfium_page_texts
from app.ingestion.parsers.pptx import parse_pptx
from app.ingestion.parsers.xlsx import parse_xlsx
from app.ingestion.pipeline import IngestionError
from app.ingestion.plausibility import letter_share, text_plausibility
from app.ingestion.text_encoding import looks_like_text

ImageSink = Callable[[bytes, str], str]
IMAGE_EXT = {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp"}
OOXML = {"docx", "pptx", "xlsx", "xlsm"}
MIN_UNKNOWN_PLAUSIBILITY = 0.9
MIN_UNKNOWN_LETTER_SHARE = 0.3


@dataclass(frozen=True)
class _LO:
    binary: str
    timeout_s: int


TEXT_PARSERS: dict[str, Callable[[Path], ParsedDocument]] = {
    "md": text_parsers.parse_markdown,
    "markdown": text_parsers.parse_markdown,
    "html": text_parsers.parse_html,
    "htm": text_parsers.parse_html,
    "json": text_parsers.parse_json,
    "xml": text_parsers.parse_xml,
    "csv": text_parsers.parse_delimited,
    "tsv": text_parsers.parse_delimited,
}


def parse_file(
    path: Path,
    ext: str,
    settings: Settings,
    *,
    image_sink: ImageSink,
    original_key: str,
    work: Path,
) -> ParsedDocument:
    """Parse ``path`` (extension ``ext``, lower-case without dot). Raises IngestionError."""
    cfg = settings.parsing
    if path.stat().st_size > cfg.max_file_mb * 1024 * 1024:
        raise IngestionError(f"file larger than {cfg.max_file_mb} MB")
    if path.stat().st_size == 0:
        raise IngestionError("empty file")
    if ext in OOXML and not zipfile.is_zipfile(path):
        raise IngestionError(f"corrupted .{ext} file (not a valid Office Open XML container)")
    lo = _LO(cfg.libreoffice_bin, cfg.libreoffice_timeout_s)

    if ext == "pdf":
        return parse_pdf(
            path,
            backend=cfg.pdf_primary_backend,
            artifacts=cfg.docling_artifacts_path,
            dpi=cfg.pdf_render_dpi,
            image_sink=image_sink,
        )
    if ext == "docx":
        doc = parse_docx(path, image_sink)
        if cfg.docx_page_mapping:
            _map_docx_pages(path, doc, work, lo)
        return doc
    if ext == "pptx":
        return parse_pptx(path, image_sink)
    if ext in ("xlsx", "xlsm"):
        return parse_xlsx(path)
    if ext in LEGACY_TARGETS:
        modern = normalise_legacy(
            path, work, binary=lo.binary, timeout_s=lo.timeout_s
        )  # Word results: changes accepted
        doc = parse_file(
            modern,
            modern.suffix.lstrip("."),
            settings,
            image_sink=image_sink,
            original_key=original_key,
            work=work / "modern",
        )
        doc.metadata["converted_from"] = ext
        return doc
    if ext in ("txt", "text"):
        return text_parsers.parse_plain(path, cfg.text_paragraph_max_lines)
    if ext == "log":
        return text_parsers.parse_plain(path, max_lines=1)  # one entry per line
    if ext in TEXT_PARSERS:
        return TEXT_PARSERS[ext](path)
    if ext in IMAGE_EXT:
        unit = ParsedUnit(
            kind="image", has_text_layer=False, blocks=[Block(kind="image", image_key=original_key)]
        )
        return ParsedDocument(units=[unit], engine="image")
    return _parse_unknown(path, ext, settings, image_sink, original_key, work, lo)


def _parse_unknown(
    path: Path,
    ext: str,
    settings: Settings,
    image_sink: ImageSink,
    original_key: str,
    work: Path,
    lo: _LO,
) -> ParsedDocument:
    """Unknown format (§5.1 9d): text if it is text, else LibreOffice, else fail.

    Text detection runs first because LibreOffice merely wraps plain text in a document.
    """
    if looks_like_text(path.read_bytes()):
        doc = text_parsers.parse_plain(path, settings.parsing.text_paragraph_max_lines)
        doc.warnings.append(f"unknown format .{ext}: parsed as plain text")
        return doc
    from app.ingestion.convert import libreoffice_convert

    try:
        converted = libreoffice_convert(
            path,
            "docx:MS Word 2007 XML",
            work / "unknown",
            binary=lo.binary,
            timeout_s=lo.timeout_s,
        )
        doc = parse_docx(converted, image_sink)
    except (IngestionError, KeyError, zipfile.BadZipFile) as exc:
        raise IngestionError(
            f"unsupported format .{ext}: not text, and LibreOffice could not convert it"
        ) from exc
    text = "\n".join(u.plain_text() for u in doc.units)
    if not text.strip():
        raise IngestionError(f"unsupported format .{ext}: no text could be extracted")
    score, letters = text_plausibility(text), letter_share(text)
    if score < MIN_UNKNOWN_PLAUSIBILITY or letters < MIN_UNKNOWN_LETTER_SHARE:
        raise IngestionError(
            f"unsupported format .{ext}: conversion produced unreadable text "
            f"(plausibility {score:.2f}, letter share {letters:.2f})"
        )
    doc.warnings.append(f"unknown format .{ext}: converted with LibreOffice")
    return doc


def _map_docx_pages(path: Path, doc: ParsedDocument, work: Path, lo: _LO) -> None:
    """Approximate page of each section via a PDF rendering (tracked changes accepted)."""
    try:
        pdf = docx_to_pdf_accepted(
            path, work / "docx_pages", binary=lo.binary, timeout_s=lo.timeout_s
        )
        pages = [set(search_tokens(t)) for t in pdfium_page_texts(pdf)]
    except IngestionError as exc:
        doc.warnings.append(f"page mapping unavailable: {exc}")
        return
    for unit in doc.units:
        probe = search_tokens(unit.plain_text())[:12]
        if not probe:
            continue
        best, best_hits = None, 0
        for n, toks in enumerate(pages, start=1):
            hits = sum(t in toks or t[::-1] in toks for t in probe)
            if hits > best_hits:
                best, best_hits = n, hits
        if best is not None and best_hits >= max(1, int(0.6 * len(probe))):
            unit.page = best
            unit.flags["approx_page"] = True
    doc.metadata["rendered_pages"] = len(pages)
