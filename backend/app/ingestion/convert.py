"""Format normalisation: accept tracked changes; convert legacy formats with LibreOffice.

Rules (Phase 1 findings, owner instructions):
* Tracked changes are accepted in our own code BEFORE any LibreOffice conversion of a
  Word file (LibreOffice prints both deleted and inserted text).
* Legacy formats are converted to OOXML (.docx/.pptx/.xlsx) and parsed from there. The
  LibreOffice .txt export is never used (it drops text boxes).
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

from app.ingestion.pipeline import IngestionError

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"

# extension -> (LibreOffice target, resulting extension)
LEGACY_TARGETS: dict[str, tuple[str, str]] = {
    "doc": ("docx:MS Word 2007 XML", "docx"),
    "rtf": ("docx:MS Word 2007 XML", "docx"),
    "odt": ("docx:MS Word 2007 XML", "docx"),
    "wpd": ("docx:MS Word 2007 XML", "docx"),
    "ppt": ("pptx:Impress MS PowerPoint 2007 XML", "pptx"),
    "odp": ("pptx:Impress MS PowerPoint 2007 XML", "pptx"),
    "xls": ("xlsx:Calc MS Excel 2007 XML", "xlsx"),
    "ods": ("xlsx:Calc MS Excel 2007 XML", "xlsx"),
}
# Word parts whose text participates in the document (body, headers excluded by design).
_WORD_PARTS = ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml", "word/comments.xml")


def accept_tracked_changes_xml(xml: bytes) -> tuple[bytes, int]:
    """Accept all revisions in one WordprocessingML part. Returns (xml, changes accepted).

    Insertions (w:ins, w:moveTo) are unwrapped; deletions (w:del, w:moveFrom) and
    paragraph-mark/property revision records are removed.
    """
    root = etree.fromstring(xml)
    count = 0
    for tag in ("del", "moveFrom"):
        for el in list(root.iter(f"{W}{tag}")):
            parent = el.getparent()
            if parent is not None and parent.tag != f"{W}rPr":  # rPr/del marks a deleted ¶
                parent.remove(el)
                count += 1
    for tag in ("ins", "moveTo"):
        for el in list(root.iter(f"{W}{tag}")):
            parent = el.getparent()
            if parent is None or parent.tag == f"{W}rPr":
                continue
            idx = parent.index(el)
            for child in list(el):
                parent.insert(idx, child)
                idx += 1
            parent.remove(el)
            count += 1
    for tag in (
        "rPrChange",
        "pPrChange",
        "sectPrChange",
        "tblPrChange",
        "trPrChange",
        "tcPrChange",
        "numberingChange",
        "moveFromRangeStart",
        "moveFromRangeEnd",
        "moveToRangeStart",
        "moveToRangeEnd",
    ):
        for el in list(root.iter(f"{W}{tag}")):
            el.getparent().remove(el)
            count += 1
    for rpr in root.iter(f"{W}rPr"):  # paragraph-mark revision flags
        for tag in ("ins", "del"):
            for el in rpr.findall(f"{W}{tag}"):
                rpr.remove(el)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True), count


def accept_tracked_changes(src: Path, dst: Path) -> int:
    """Write a copy of ``src`` (.docx) with every tracked change accepted. Returns count."""
    total = 0
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in _WORD_PARTS:
                data, n = accept_tracked_changes_xml(data)
                total += n
            zout.writestr(item, data)
    return total


def libreoffice_convert(
    src: Path, target: str, out_dir: Path, *, binary: str = "soffice", timeout_s: int = 180
) -> Path:
    """Convert one file with LibreOffice headless (isolated profile). Raises IngestionError."""
    exe = shutil.which(binary) or binary
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lo-profile-") as profile:
        cmd = [
            exe,
            f"-env:UserInstallation=file://{profile}",
            "--headless",
            "--norestore",
            "--convert-to",
            target,
            "--outdir",
            str(out_dir),
            str(src),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            raise IngestionError(f"LibreOffice conversion timed out after {timeout_s}s") from exc
        except FileNotFoundError as exc:
            raise IngestionError("LibreOffice is not installed") from exc
    out = out_dir / f"{src.stem}.{target.split(':', 1)[0]}"
    if not out.exists() or out.stat().st_size == 0:
        raise IngestionError(
            f"LibreOffice could not convert {src.suffix} file: {proc.stderr.strip()[-300:]}"
        )
    return out


def normalise_legacy(src: Path, work: Path, *, binary: str, timeout_s: int) -> Path:
    """Convert a legacy office file to OOXML. Word results get tracked changes accepted."""
    ext = src.suffix.lower().lstrip(".")
    target, new_ext = LEGACY_TARGETS[ext]
    converted = libreoffice_convert(src, target, work / "lo", binary=binary, timeout_s=timeout_s)
    if new_ext == "docx":
        work.mkdir(parents=True, exist_ok=True)
        accepted = work / f"{src.stem}.accepted.docx"
        accept_tracked_changes(converted, accepted)
        return accepted
    return converted


def docx_to_pdf_accepted(src: Path, work: Path, *, binary: str, timeout_s: int) -> Path:
    """Render a .docx to PDF AFTER accepting tracked changes (for page mapping/previews)."""
    work.mkdir(parents=True, exist_ok=True)
    accepted = work / f"{src.stem}.accepted.docx"
    accept_tracked_changes(src, accepted)
    return libreoffice_convert(accepted, "pdf", work / "pdf", binary=binary, timeout_s=timeout_s)
