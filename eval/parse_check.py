"""Fact-level extraction check: parse every corpus file with the production parsers and
verify each text-layer placement's evidence appears in the matching parsed unit.

Run: ``python -m eval.parse_check --corpus eval/corpus``. Used by tests and reports.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.core.settings import Settings
from app.ingestion.model import ParsedDocument, ParsedUnit
from app.ingestion.parsers.registry import parse_file
from app.ingestion.pipeline import IngestionError
from eval.generate_corpus.manifest import FileEntry, Manifest, Placement
from eval.generate_corpus.verify import normalize, tokens_present


@dataclass
class ParseCheck:
    """Outcome of parsing the corpus."""

    parsed: dict[str, ParsedDocument] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    checked: int = 0
    misses: list[str] = field(default_factory=list)
    status_errors: list[str] = field(default_factory=list)


def unit_for(doc: ParsedDocument, pl: Placement) -> list[ParsedUnit]:
    """Parsed units that correspond to a placement's location."""
    r = pl.ref
    if r.page is not None:
        return [u for u in doc.units if u.page == r.page and u.kind == "page"] or [
            u for u in doc.units if u.page == r.page
        ]
    if r.slide is not None:
        return [u for u in doc.units if u.slide == r.slide]
    if r.sheet is not None:
        return [u for u in doc.units if u.sheet == r.sheet]
    if r.section is not None:
        last = r.section.split(" > ")[-1]
        return [
            u for u in doc.units if u.heading_path and u.heading_path.split(" > ")[-1] == last
        ] or doc.units
    if r.line_start is not None and r.line_end is not None:
        out = []
        for u in doc.units:
            for b in u.blocks:
                if (
                    b.line_start
                    and b.line_end
                    and b.line_start <= r.line_end
                    and b.line_end >= r.line_start
                ):
                    out.append(ParsedUnit(kind=u.kind, blocks=[b]))
        return out
    return doc.units


def found(entry: FileEntry, evidence: str, units: list[ParsedUnit]) -> bool:
    """Evidence present in the units' text (token match with reversal for PDFs)."""
    text = "\n".join(u.plain_text() for u in units)
    if entry.format == "pdf":
        return tokens_present(evidence, text)
    return normalize(evidence) in normalize(text) or tokens_present(evidence, text)


def check_corpus(corpus: Path, settings: Settings | None = None) -> ParseCheck:
    """Parse all files and check every text placement."""
    settings = settings or Settings()
    m = Manifest.load(corpus / "manifest.json")
    out = ParseCheck()
    for entry in m.files:
        path = corpus / entry.path
        ext = path.suffix.lower().lstrip(".")
        try:
            with tempfile.TemporaryDirectory() as work:
                doc = parse_file(
                    path,
                    ext,
                    settings,
                    image_sink=lambda b, e: "image",
                    original_key=entry.path,
                    work=Path(work),
                )
        except IngestionError as exc:
            out.failed[entry.path] = str(exc)
            if entry.expected_status != "failed":
                out.status_errors.append(f"{entry.path}: unexpectedly failed: {exc}")
            continue
        out.parsed[entry.path] = doc
        if entry.expected_status == "failed":
            out.status_errors.append(f"{entry.path}: expected to fail but parsed")
        for pl in entry.placements:
            if pl.check != "text":
                continue
            out.checked += 1
            if not found(entry, pl.evidence, unit_for(doc, pl)):
                out.misses.append(f"{entry.path} [{pl.ref.label()}] {pl.fact_id}: {pl.evidence!r}")
    return out


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    args = ap.parse_args(argv)
    res = check_corpus(args.corpus)
    for e in res.status_errors:
        print("STATUS", e)
    for miss in res.misses:
        print("MISS  ", miss)
    print(
        f"parsed {len(res.parsed)}, failed {len(res.failed)} (as expected: "
        f"{not res.status_errors}); text placements found "
        f"{res.checked - len(res.misses)}/{res.checked}"
    )
    return 1 if (res.misses or res.status_errors) else 0


if __name__ == "__main__":
    sys.exit(main())
