"""Cross-checks between an evaluation dataset and the synthetic corpus manifest.

Used by both ``build.py`` (when generating the JSONL) and ``validate.py`` (on the JSONL
alone), so a hand-edited dataset is held to the same standard as a generated one.
"""

from __future__ import annotations

import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from app.evaluation.dataset import Category, EvalQuestion, SourceRef
from eval.generate_corpus.manifest import FileEntry, Manifest
from eval.generate_corpus.verify import (
    WHOLE,
    docx_units,
    html_units,
    modernise,
    normalize,
    pdf_pages,
    pptx_units,
    xlsx_units,
)

# Minimum questions per category for the synthetic set (section 13 coverage).
MIN_PER_CATEGORY = {
    Category.FACT: 15,
    Category.TABLE_FACT: 8,
    Category.TABLE_CALC: 10,
    Category.OCR_IMAGE: 8,
    Category.CROSS_LINGUAL: 10,
    Category.COMPARE: 4,
    Category.SUMMARY: 4,
    Category.FOLLOW_UP: 5,
    Category.VERSION: 3,
    Category.PERMISSION: 4,
    Category.UNANSWERABLE: 6,
    Category.METADATA: 3,
    Category.CONFLICTING_SOURCES: 5,
}
TARGET_AR_SHARE = (0.65, 0.75)


@dataclass
class CorpusIndex:
    """Manifest plus lazily extracted text for each file/unit."""

    corpus: Path
    manifest: Manifest
    _modern: dict[str, Path] = field(default_factory=dict)
    _cache: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, corpus: Path) -> CorpusIndex:
        """Load the manifest and convert legacy files once (LibreOffice)."""
        idx = cls(corpus, Manifest.load(corpus / "manifest.json"))
        tmp = Path(tempfile.mkdtemp(prefix="dataset-check-"))
        idx._modern = modernise(idx.manifest.files, corpus, tmp)
        return idx

    def entry(self, path: str) -> FileEntry | None:
        """Manifest entry or None."""
        try:
            return self.manifest.file(path)
        except KeyError:
            return None

    def units(self, e: FileEntry) -> dict[str, str]:
        """All text units of a file keyed by a locator string; WHOLE = everything."""
        if e.path in self._cache:
            return self._cache[e.path]
        f = self._modern.get(e.path, self.corpus / e.path)
        u: dict[str, str] = {}
        if e.expected_status == "failed" or e.format in ("png", "jpg", "jpeg", "tiff", "bin"):
            u = {WHOLE: ""}
        elif e.format in ("docx", "doc", "odt", "rtf"):
            u = {f"section:{k}": v for k, v in docx_units(f).items()}
            u[WHOLE] = u.pop(f"section:{WHOLE}")
        elif e.format in ("pptx", "ppt"):
            for n, s in pptx_units(f).items():
                u[f"slide:{n}"] = s["text"] + "\n" + s["notes"]
        elif e.format in ("xlsx", "xls"):
            u = {f"sheet:{k}": v for k, v in xlsx_units(f).items()}
        elif e.format == "pdf":
            u = {f"page:{i}": t for i, t in enumerate(pdf_pages(f), start=1)}
        else:
            raw = f.read_bytes().decode(e.encoding or "utf-8")
            if e.format == "html":
                u = {f"section:{k}": v for k, v in html_units(raw).items()}
                u[WHOLE] = u.pop(f"section:{WHOLE}")
            else:
                u = {WHOLE: raw}
                for i, line in enumerate(raw.splitlines(), start=1):
                    u[f"line:{i}"] = line
        u.setdefault(WHOLE, "\n".join(u.values()))
        self._cache[e.path] = u
        return u

    def ref_text(self, ref: SourceRef) -> str:
        """Text of the unit a SourceRef points to ('' for pixels-only units)."""
        e = self.entry(ref.file)
        assert e is not None
        u = self.units(e)
        if ref.page is not None:
            return u.get(f"page:{ref.page}", "")
        if ref.slide is not None:
            return u.get(f"slide:{ref.slide}", "")
        if ref.sheet is not None and e.format in ("xlsx", "xls"):
            return u.get(f"sheet:{ref.sheet}", "")
        if ref.section is not None:
            return u.get(f"section:{ref.section}", u[WHOLE])
        if ref.line_start is not None and ref.line_end is not None:
            return "\n".join(
                u.get(f"line:{i}", "") for i in range(ref.line_start, ref.line_end + 1)
            )
        return u[WHOLE]


def _alternatives_found(item: str, haystack: str) -> bool:
    return any(normalize(alt) in haystack for alt in item.split("|") if alt.strip())


def check_against_corpus(questions: list[EvalQuestion], idx: CorpusIndex) -> list[str]:
    """Return human-readable problems; empty list = consistent."""
    errs: list[str] = []
    m = idx.manifest
    evidence_at: dict[SourceRef, list[str]] = {}
    for f in m.files:
        for p in f.placements:
            evidence_at.setdefault(p.ref, []).append(p.evidence)
    computed = " ".join(m.computed.values())
    for q in questions:
        where = f"{q.id}:"
        if q.user_role not in m.roles:
            errs.append(f"{where} unknown role {q.user_role!r}")
        # Computed aggregates (counts, sums) are legitimate evidence only for questions
        # answered from tables; otherwise a stray number like "14" would match anything.
        table_formats = {"xlsx", "xls", "csv", "tsv", "json"}
        from_table = any(
            (e := idx.entry(r.file)) is not None and e.format in table_formats
            for r in q.expected_sources
        )
        hay_parts = [computed] if from_table else []
        for ref in q.expected_sources:
            e = idx.entry(ref.file)
            if e is None:
                errs.append(f"{where} source file {ref.file!r} not in corpus")
                continue
            if not e.is_latest:
                errs.append(f"{where} source {ref.file} is a superseded version")
            if e.expected_status == "failed":
                errs.append(f"{where} source {ref.file} is expected to fail ingestion")
            if q.user_role not in e.allowed_roles:
                errs.append(f"{where} role {q.user_role} cannot see source {ref.file}")
            whole = ref == SourceRef(file=ref.file)
            hits = evidence_at.get(ref, [])
            if not whole and not hits:
                errs.append(f"{where} source {ref.label()} matches no manifest placement")
            hay_parts += hits
            if whole:
                hay_parts += [p.evidence for p in e.placements]
            hay_parts.append(idx.ref_text(ref))
        for path in q.forbidden_sources:
            e = idx.entry(path)
            if e is None:
                errs.append(f"{where} forbidden file {path!r} not in corpus")
                continue
            if q.category is Category.PERMISSION and q.user_role in e.allowed_roles:
                errs.append(f"{where} permission test, but {q.user_role} CAN see {path}")
            if q.category is Category.VERSION and e.is_latest:
                errs.append(f"{where} version test forbids {path}, which is the latest version")
        haystack = normalize(" ".join(hay_parts))
        for item in q.answer_must_contain:
            if not _alternatives_found(item, haystack):
                errs.append(f"{where} must-contain value {item!r} not found in its sources")
        if "{" in q.expected_answer or any("{" in x for x in q.answer_must_contain):
            errs.append(f"{where} unresolved {{placeholder}} left in answer")
    return errs


def coverage_problems(questions: list[EvalQuestion]) -> list[str]:
    """Category minimums and Arabic share for the synthetic set."""
    errs = []
    counts = Counter(q.category for q in questions)
    for cat, minimum in MIN_PER_CATEGORY.items():
        if counts[cat] < minimum:
            errs.append(f"category {cat.value}: {counts[cat]} questions, minimum {minimum}")
    ar = sum(q.language == "ar" for q in questions) / max(len(questions), 1)
    lo, hi = TARGET_AR_SHARE
    if not lo <= ar <= hi:
        errs.append(f"Arabic share {ar:.0%} outside target {lo:.0%}-{hi:.0%}")
    return errs


def stats(questions: list[EvalQuestion]) -> str:
    """Short Markdown table of counts by category and language."""
    rows = Counter((q.category.value, q.language) for q in questions)
    cats = sorted({c for c, _ in rows})
    lines = ["| category | ar | en | total |", "|---|---:|---:|---:|"]
    for c in cats:
        a, e = rows[(c, "ar")], rows[(c, "en")]
        lines.append(f"| {c} | {a} | {e} | {a + e} |")
    a = sum(q.language == "ar" for q in questions)
    lines.append(f"| **total** | {a} | {len(questions) - a} | {len(questions)} |")
    return "\n".join(lines)


__all__ = ["CorpusIndex", "check_against_corpus", "coverage_problems", "stats"]
