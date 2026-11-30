"""Verify the corpus ground truth by re-extracting every file independently.

For each placement in ``manifest.json``:

* ``text``: the evidence must be present in the stated unit (page / slide / sheet /
  section / line range) of the file's text layer.
* ``ocr_only``: the evidence must be ABSENT from the text layer, proving the fact can only
  be recovered by OCR / a vision model.
* ``unreadable``: the file must really fail to open without a password; with the
  manifest's test password it must contain the evidence on the stated page.

Also checks expected-failure files fail, and tracked-change deletions are not in the
final text. Run: ``python -m eval.generate_corpus.verify --corpus eval/corpus``.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import pypdfium2 as pdfium
from lxml import etree
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PdfReader

from eval.generate_corpus import lo
from eval.generate_corpus.manifest import FileEntry, Manifest, Placement

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_TASHKEEL = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_TOKEN = re.compile(r"[0-9]+|[a-z]+|[ء-ي]+")
WHOLE = "__whole__"


def normalize(text: str) -> str:
    """Comparison form: NFC, no tashkeel/tatweel, Western digits, lower-case, single spaces.

    Deliberately NOT NFKC: presentation-form glyphs must stay distinguishable so that a
    broken text layer is detected as broken.
    """
    text = unicodedata.normalize("NFC", text).translate(_AR_DIGITS)
    text = _TASHKEEL.sub("", text).lower()
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> list[str]:
    """Script-homogeneous tokens of normalised text (splits 'PRC07' into 'prc', '07')."""
    return _TOKEN.findall(normalize(text))


def tokens_present(evidence: str, text: str) -> bool:
    """All evidence tokens occur in ``text`` (as-is or reversed: pdfium reverses some words)."""
    have = set(tokens(text))
    return all(t in have or t[::-1] in have for t in tokens(evidence))


# --------------------------------------------------------------------------- extractors
def docx_units(path: Path) -> dict[str, str]:
    """Final text of a .docx (insertions accepted, deletions dropped), by heading path.

    Text boxes are attributed to the section they appear in; footnotes to the section of
    their reference. Key ``WHOLE`` holds everything.
    """
    with zipfile.ZipFile(path) as z:
        root = etree.fromstring(z.read("word/document.xml"))
        notes: dict[str, str] = {}
        if "word/footnotes.xml" in z.namelist():
            for fn in etree.fromstring(z.read("word/footnotes.xml")).iter(f"{W}footnote"):
                notes[fn.get(f"{W}id")] = "".join(t.text or "" for t in fn.iter(f"{W}t"))
    units: dict[str, list[str]] = {WHOLE: []}
    path_stack: list[str] = []
    body = root.find(f"{W}body")
    for p in body.iter(f"{W}p"):
        if any(a.tag == f"{W}txbxContent" for a in p.iterancestors()):
            continue  # already in its anchor paragraph's text (p.iter visits nested w:t)
        style = p.find(f"{W}pPr/{W}pStyle")
        text = "".join(t.text or "" for t in p.iter(f"{W}t"))
        for ref in p.iter(f"{W}footnoteReference"):
            text += " " + notes.get(ref.get(f"{W}id"), "")
        sid = style.get(f"{W}val") if style is not None else ""
        m = re.fullmatch(r"Heading(\d)", sid or "")
        if m:
            level = int(m.group(1))
            path_stack = [*path_stack[: level - 1], text.strip()]
        key = " > ".join(path_stack)
        units.setdefault(key, []).append(text)
        units[WHOLE].append(text)
    return {k: "\n".join(v) for k, v in units.items()}


def docx_deleted_text(path: Path) -> str:
    """Text inside tracked deletions."""
    with zipfile.ZipFile(path) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    return "".join(t.text or "" for t in root.iter(f"{W}delText"))


def docx_bold_paragraphs(path: Path) -> set[str]:
    """Paragraphs whose runs are all bold (format-implied headings in unstyled docs)."""
    with zipfile.ZipFile(path) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    out = set()
    for p in root.iter(f"{W}p"):
        runs = [r for r in p.iter(f"{W}r") if r.find(f"{W}t") is not None]
        if runs and all(r.find(f"{W}rPr/{W}b") is not None for r in runs):
            out.add("".join(t.text or "" for t in p.iter(f"{W}t")).strip())
    return out


def pptx_units(path: Path) -> dict[int, dict[str, str]]:
    """Per slide: text of shapes/tables/charts ('text') and speaker notes ('notes')."""
    prs = Presentation(str(path))
    out: dict[int, dict[str, str]] = {}

    def walk(shapes: object) -> list[str]:
        parts: list[str] = []
        for sh in shapes:  # type: ignore[attr-defined]
            if sh.shape_type == 6:  # group
                parts += walk(sh.shapes)
            if sh.has_text_frame:
                parts.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                parts += [c.text for row in sh.table.rows for c in row.cells]
            if getattr(sh, "has_chart", False) and sh.has_chart:
                ch = sh.chart
                parts += [str(x) for x in ch.plots[0].categories]
                for s in ch.series:
                    parts += [s.name] + [f"{v:g}" for v in s.values]
        return parts

    for i, slide in enumerate(prs.slides, start=1):
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        out[i] = {"text": "\n".join(walk(slide.shapes)), "notes": notes}
    return out


def xlsx_units(path: Path) -> dict[str, str]:
    """Per sheet: all cell values (dates as ISO)."""
    wb = load_workbook(path, read_only=True, data_only=True)
    out = {}
    for ws in wb.worksheets:
        vals = []
        for row in ws.iter_rows(values_only=True):
            vals += [
                v.isoformat() if hasattr(v, "isoformat") else str(v) for v in row if v is not None
            ]
        out[ws.title] = "\n".join(vals)
    return out


def pdf_pages(path: Path, password: str | None = None) -> list[str]:
    """Text layer per page (pypdfium2)."""
    pdf = pdfium.PdfDocument(str(path), password=password)
    try:
        return [page.get_textpage().get_text_range() for page in pdf]
    finally:
        pdf.close()


class _HTMLSections(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.skip = 0
        self.stack: list[str] = []
        self.heading: int | None = None
        self.buf = ""
        self.units: dict[str, list[str]] = {WHOLE: []}

    def handle_starttag(self, tag: str, attrs: object) -> None:
        if tag in ("script", "style", "title"):  # <title> is metadata, not page text
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self.heading, self.buf = int(tag[1]), ""

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "title"):
            self.skip -= 1
        elif self.heading and tag == f"h{self.heading}":
            self.stack = [*self.stack[: self.heading - 1], self.buf.strip()]
            self.heading = None

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if self.heading:
            self.buf += data
        key = " > ".join(self.stack)
        self.units.setdefault(key, []).append(data)
        self.units[WHOLE].append(data)


def html_units(text: str) -> dict[str, str]:
    """Visible HTML text (script/style removed) by heading path."""
    p = _HTMLSections()
    p.feed(text)
    return {k: " ".join(v) for k, v in p.units.items()}


def md_units(text: str) -> dict[str, str]:
    """Markdown text by heading path."""
    units: dict[str, list[str]] = {WHOLE: []}
    stack: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            level = len(m.group(1))
            stack = [*stack[: level - 1], m.group(2).strip()]
        units.setdefault(" > ".join(stack), []).append(line)
        units[WHOLE].append(line)
    return {k: "\n".join(v) for k, v in units.items()}


# --------------------------------------------------------------------------- checks
@dataclass
class Report:
    """Verification result."""

    checked: int = 0
    errors: list[str] = field(default_factory=list)

    def fail(self, entry: FileEntry, msg: str) -> None:
        """Record a failure."""
        self.errors.append(f"{entry.path}: {msg}")


def _unit_text(entry: FileEntry, file: Path, pl: Placement, cache: dict[str, object]) -> str:
    """Text of the unit a placement points to (raises KeyError if the unit is missing)."""
    ref = pl.ref
    fmt = entry.format
    if fmt in ("docx", "doc", "odt", "rtf"):
        units = cache.setdefault("units", docx_units(file))
        assert isinstance(units, dict)
        if ref.section is None:
            return str(units[WHOLE])
        if ref.section in units:
            return str(units[ref.section])
        # Unstyled document: the section must exist as a bold paragraph; check the whole text.
        bold = cache.setdefault("bold", docx_bold_paragraphs(file))
        assert isinstance(bold, set)
        if ref.section.split(" > ")[-1] not in bold:
            raise KeyError(f"section {ref.section!r} not found as heading or bold line")
        return str(units[WHOLE])
    if fmt in ("pptx", "ppt"):
        slides = cache.setdefault("slides", pptx_units(file))
        assert isinstance(slides, dict)
        s = slides[ref.slide]
        return s["notes"] if pl.part == "notes" else s["text"]
    if fmt in ("xlsx", "xls"):
        sheets = cache.setdefault("sheets", xlsx_units(file))
        assert isinstance(sheets, dict)
        return str(sheets[ref.sheet])
    if fmt == "pdf":
        pages = cache.setdefault("pages", pdf_pages(file))
        assert isinstance(pages, list)
        return str(pages[ref.page - 1])  # type: ignore[operator]
    raw = file.read_bytes().decode(entry.encoding or "utf-8")
    if fmt in ("csv", "tsv"):
        if ref.sheet != file.stem:
            raise KeyError(f"delimited files use sheet=<file stem>, got {ref.sheet!r}")
        rows = csv.reader(io.StringIO(raw), delimiter="\t" if fmt == "tsv" else ",")
        return "\n".join(" ".join(r) for r in rows)
    if ref.line_start is not None:
        lines = raw.splitlines()
        return "\n".join(lines[ref.line_start - 1 : ref.line_end])
    if fmt == "html":
        return html_units(raw)[ref.section or WHOLE]
    if fmt == "md":
        return md_units(raw)[ref.section or WHOLE]
    return raw


def _contains(fmt: str, evidence: str, text: str) -> bool:
    if fmt == "pdf":
        return tokens_present(evidence, text)
    return normalize(evidence) in normalize(text)


def modernise(entries: list[FileEntry], corpus: Path, tmp: Path) -> dict[str, Path]:
    """Convert legacy files back to OOXML with LibreOffice so they can be read."""
    target = {"doc": "docx", "odt": "docx", "rtf": "docx", "ppt": "pptx", "xls": "xlsx"}
    out: dict[str, Path] = {}
    for fmt, tgt in target.items():
        group = [e for e in entries if e.format == fmt]
        conv = lo.convert([corpus / e.path for e in group], tgt, tmp / fmt)
        out |= {e.path: p for e, p in zip(group, conv, strict=True)}
    return out


def verify(corpus: Path) -> Report:
    """Verify every placement and expected failure in the corpus."""
    manifest = Manifest.load(corpus / "manifest.json")
    rep = Report()
    with tempfile.TemporaryDirectory(prefix="verify-") as tmpdir:
        modern = modernise(manifest.files, corpus, Path(tmpdir))
        for entry in manifest.files:
            file = modern.get(entry.path, corpus / entry.path)
            _check_expected_status(entry, corpus / entry.path, rep)
            cache: dict[str, object] = {}
            for pl in entry.placements:
                rep.checked += 1
                if pl.check == "unreadable":
                    _check_unreadable(entry, corpus / entry.path, pl, rep)
                    continue
                if entry.format in ("png", "jpg", "jpeg", "tiff"):
                    continue  # pixels only: no text layer exists by definition
                try:
                    text = _unit_text(entry, file, pl, cache)
                except (KeyError, IndexError, TypeError) as exc:
                    rep.fail(entry, f"{pl.fact_id}: location {pl.ref.label()} invalid ({exc})")
                    continue
                found = _contains(entry.format, pl.evidence, text)
                if pl.check == "text" and not found:
                    rep.fail(entry, f"{pl.fact_id}: {pl.evidence!r} not in {pl.ref.label()}")
                if pl.check == "ocr_only" and found:
                    rep.fail(
                        entry,
                        f"{pl.fact_id}: {pl.evidence!r} IS in the text layer "
                        "(should be image-only)",
                    )
            if "tracked_changes" in entry.features:
                deleted = docx_deleted_text(file)
                final = docx_units(file)[WHOLE]
                if not deleted or normalize(f"at least {deleted} characters") in normalize(final):
                    rep.fail(entry, "tracked deletion missing or leaked into final text")
            if "presentation_form_glyphs" in entry.features:
                # The trap must be real: a naive extractor (pypdf) sees presentation forms,
                # even though pdfium (used for the placement check) recovers logical text.
                naive = "".join(pg.extract_text() for pg in PdfReader(file).pages)
                if not re.search("[\ufb50-\ufdff\ufe70-\ufeff]", naive):
                    rep.fail(entry, "expected presentation-form glyphs in the raw text layer")
    return rep


def _check_expected_status(entry: FileEntry, file: Path, rep: Report) -> None:
    if entry.expected_status != "failed":
        return
    if entry.format == "pdf":
        try:
            pdf_pages(file)
        except pdfium.PdfiumError:
            return
        rep.fail(entry, "expected to fail but opened without a password")
    elif entry.format == "bin":
        out = subprocess.run(["file", "-b", str(file)], capture_output=True, text=True).stdout
        if "text" in out.lower():
            rep.fail(entry, f"binary fixture looks like text: {out.strip()}")


def _check_unreadable(entry: FileEntry, file: Path, pl: Placement, rep: Report) -> None:
    if not entry.password:
        return
    pages = pdf_pages(file, password=entry.password)
    if not tokens_present(pl.evidence, pages[pl.ref.page - 1]):  # type: ignore[operator]
        rep.fail(entry, f"{pl.fact_id}: not found even with the test password")


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description="Verify corpus ground truth")
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    args = ap.parse_args(argv)
    rep = verify(args.corpus)
    for e in rep.errors:
        print("FAIL", e)
    print(f"Checked {rep.checked} placements: {len(rep.errors)} problem(s).")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
