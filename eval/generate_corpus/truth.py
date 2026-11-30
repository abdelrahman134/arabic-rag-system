"""Ground-truth text of every unit (page / slide / section / sheet / file) in the corpus.

Used to measure extraction accuracy (CER/WER) in Phase 2. Written to
``ground_truth.json`` next to the manifest.

Unit kinds:
  text    - the unit's text is all in the file's text layer
  pixels  - the unit's text exists only as pixels (scan, image, image-only slide)
  mixed   - text layer plus text inside embedded images
  table   - spreadsheet/CSV content (rows tab-separated); measured with table metrics

Excluded by design: running headers/footers and page numbers (the pipeline must remove
them), chart series values (measured by the chart/VLM path, not CER), comments.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from lxml import etree
from pydantic import BaseModel, ConfigDict

from app.evaluation.dataset import SourceRef

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
IMG = "\x00IMG\x00"
UnitKind = Literal["text", "pixels", "mixed", "table"]


class UnitTruth(BaseModel):
    """True text of one unit."""

    model_config = ConfigDict(extra="forbid")

    ref: SourceRef
    kind: UnitKind
    text: str


@dataclass
class TruthRecorder:
    """Collects builder-side knowledge that cannot be derived from the output files."""

    pixels: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    pdf_sources: dict[str, tuple[Path, Literal["text", "pixels"]]] = field(default_factory=dict)
    pdf_lines: dict[str, list[str]] = field(default_factory=dict)
    modern_sources: dict[str, Path] = field(default_factory=dict)

    def pixel_text(self, path: str, text: str, **locator: object) -> None:
        """Record text that a builder drew into an image inside unit ``locator``."""
        key = SourceRef(file=path, **locator).model_dump_json()  # type: ignore[arg-type]
        self.pixels.setdefault((path, key), []).append(text)


def _para_text(p: etree._Element) -> str:
    return "".join(t.text or "" for t in p.iter(f"{W}t"))


def docx_page_texts(path: Path) -> list[str]:
    """Body text of a .docx split at hard page breaks; images become an IMG placeholder.

    Footnotes are appended to the page holding their reference.
    """
    with zipfile.ZipFile(path) as z:
        body = etree.fromstring(z.read("word/document.xml")).find(f"{W}body")
        notes: dict[str, str] = {}
        if "word/footnotes.xml" in z.namelist():
            for fn in etree.fromstring(z.read("word/footnotes.xml")).iter(f"{W}footnote"):
                notes[fn.get(f"{W}id")] = _para_text(fn)
    pages: list[list[str]] = [[]]
    for child in body:
        if child.tag == f"{W}p":
            text = _para_text(child)
            if child.find(f".//{W}drawing") is not None or child.find(f".//{W}pict") is not None:
                text = (text + " " + IMG).strip()
            for ref in child.iter(f"{W}footnoteReference"):
                text += " " + notes.get(ref.get(f"{W}id"), "")
            if text.strip():
                pages[-1].append(text)
            if any(br.get(f"{W}type") == "page" for br in child.iter(f"{W}br")):
                pages.append([])
        elif child.tag == f"{W}tbl":
            for row in child.iter(f"{W}tr"):
                cells = [_para_text(tc).strip() for tc in row.iter(f"{W}tc")]
                pages[-1].append(" ".join(cells))
    while pages and not pages[-1]:
        pages.pop()
    return ["\n".join(p) for p in pages]


def _fill_images(text: str, images: list[str]) -> tuple[str, bool]:
    used = False
    while IMG in text and images:
        text = text.replace(IMG, images.pop(0), 1)
        used = True
    return text.replace(IMG, "").strip(), used


def build_truth(
    corpus: Path, files: list[object], rec: TruthRecorder
) -> dict[str, list[UnitTruth]]:
    """Compute ground truth for every non-failed file in the manifest."""
    # Imported here: verify -> lo -> context -> truth would otherwise be circular.
    from eval.generate_corpus.verify import WHOLE, docx_units, html_units, pptx_units, xlsx_units

    out: dict[str, list[UnitTruth]] = {}
    for entry in files:
        path: str = entry.path  # type: ignore[attr-defined]
        fmt: str = entry.format  # type: ignore[attr-defined]
        if entry.expected_status == "failed":  # type: ignore[attr-defined]
            continue
        units: list[UnitTruth] = []
        pix = {k: v for (p, k), v in rec.pixels.items() if p == path}
        file = rec.modern_sources.get(path, corpus / path)
        if fmt == "pdf":
            if path in rec.pdf_lines:
                units.append(
                    UnitTruth(
                        ref=SourceRef(file=path, page=1),
                        kind="text",
                        text="\n".join(rec.pdf_lines[path]),
                    )
                )
            else:
                src, layer = rec.pdf_sources[path]
                images = [t for v in pix.values() for t in v]
                for n, page in enumerate(docx_page_texts(src), start=1):
                    text, used = _fill_images(page, images)
                    kind: UnitKind = "pixels" if layer == "pixels" else "mixed" if used else "text"
                    units.append(UnitTruth(ref=SourceRef(file=path, page=n), kind=kind, text=text))
        elif fmt in ("docx", "doc", "odt", "rtf"):
            for section, text in docx_units(file).items():
                if section == WHOLE:
                    continue
                ref = SourceRef(file=path, section=section) if section else SourceRef(file=path)
                extra = pix.get(ref.model_dump_json(), [])
                body = text.strip()
                if extra:
                    body = (body + "\n" + "\n".join(extra)).strip()
                if body:
                    units.append(UnitTruth(ref=ref, kind="mixed" if extra else "text", text=body))
        elif fmt in ("pptx", "ppt"):
            for n, s in pptx_units(file).items():
                ref = SourceRef(file=path, slide=n)
                extra = pix.get(ref.model_dump_json(), [])
                text = "\n".join(x for x in (s["text"], s["notes"], *extra) if x.strip())
                kind = "pixels" if extra and not s["text"].strip() else "mixed" if extra else "text"
                units.append(UnitTruth(ref=ref, kind=kind, text=text))
        elif fmt in ("xlsx", "xls"):
            for sheet, text in xlsx_units(file).items():
                units.append(
                    UnitTruth(ref=SourceRef(file=path, sheet=sheet), kind="table", text=text)
                )
        elif fmt in ("png", "jpg", "jpeg", "tiff"):
            text = "\n".join(t for v in pix.values() for t in v)
            units.append(UnitTruth(ref=SourceRef(file=path), kind="pixels", text=text))
        else:
            raw = file.read_bytes().decode(entry.encoding or "utf-8")  # type: ignore[attr-defined]
            if fmt in ("csv", "tsv"):
                rows = csv.reader(io.StringIO(raw), delimiter="\t" if fmt == "tsv" else ",")
                text = "\n".join("\t".join(r) for r in rows)
                units.append(
                    UnitTruth(
                        ref=SourceRef(file=path, sheet=Path(path).stem), kind="table", text=text
                    )
                )
            elif fmt == "html":
                units.append(
                    UnitTruth(ref=SourceRef(file=path), kind="text", text=html_units(raw)[WHOLE])
                )
            else:
                units.append(
                    UnitTruth(ref=SourceRef(file=path), kind="text", text=raw.replace("\r\n", "\n"))
                )
        out[path] = units
    return out


def save_truth(path: Path, truth: dict[str, list[UnitTruth]]) -> None:
    """Write ground truth as UTF-8 JSON."""
    data = {
        k: [u.model_dump(mode="json", exclude_defaults=False) for u in v]
        for k, v in sorted(truth.items())
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")


def load_truth(path: Path) -> dict[str, list[UnitTruth]]:
    """Read ``ground_truth.json``."""
    raw = json.loads(path.read_text("utf-8"))
    return {k: [UnitTruth.model_validate(u) for u in v] for k, v in raw.items()}
