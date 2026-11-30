"""Where does the character error rate come from? (Phase 2 review questions 1 and 2.)

Every scored unit is compared with its ground truth at five successively more lenient
levels. The CER drop between two levels is the share of errors caused by what that step
removes:

  L0 raw          NFC only. Whitespace and line breaks count.
  L1 strict       whitespace collapsed, Markdown/table pipes removed (= "CER" in the
                  ingestion report)
  L2 no punct     + punctuation and symbols removed (Unicode P*/S*, e.g. ، . : % × leader
                  dots)
  L3 orthography  + Arabic search normalisation (diacritics, tatweel, alef/ya/ta-marbuta
                  variants)
  L4 order-free   + words sorted on both sides: reading-order / layout differences (e.g.
                  table cells read in another order) no longer count

What remains at L4 are real character and word errors. Word-level errors are also counted
order-free at L3: *missing* truth words and *spurious* extracted words.

The attribution depends on the order of the steps (an error is assigned to the first step
that removes it). Differences can be slightly negative when a step changes alignment.

Section 1 covers the direct path (per file type, table units separately). Section 2 covers
the OCR path: units that ingestion routed to OCR (Nuqta, as deployed), and the three OCR
engines of the OCR benchmark on the same images, per image category.

Run (after ingesting the corpus and running the OCR benchmark):
  python -m eval.accuracy_breakdown --corpus eval/corpus
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.arabic import normalize_arabic
from app.core.settings import Settings
from app.db.models import Document, DocumentVersion, Unit
from app.db.session import session_scope
from eval.extraction_report import STRUCTURED, _leaf_values, _match, unit_text
from eval.generate_corpus.manifest import Manifest
from eval.generate_corpus.truth import load_truth
from eval.metrics import cer, strict_form

REPORTS = Path(__file__).resolve().parent / "reports"
LEVELS = ("L0", "L1", "L2", "L3", "L4")
STEP_NAMES = {
    "whitespace": ("L0", "L1"),
    "punctuation": ("L1", "L2"),
    "orthography": ("L2", "L3"),
    "order": ("L3", "L4"),
}
_BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\u061c]")
WORD_ERROR_THRESHOLD = 0.01  # show examples above 1 % missing or spurious words


def _no_punct(text: str) -> str:
    kept = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in text)
    return " ".join(kept.split())


def forms(text: str) -> dict[str, str]:
    """The five comparison levels of ``text``."""
    l0 = unicodedata.normalize("NFC", _BIDI.sub("", text)).strip()
    l1 = strict_form(text)
    l2 = _no_punct(l1)
    l3 = " ".join(normalize_arabic(l2).split())
    l4 = " ".join(sorted(l3.split()))
    return {"L0": l0, "L1": l1, "L2": l2, "L3": l3, "L4": l4}


def breakdown(truth: str, hyp: str) -> dict[str, Any]:
    """CER at every level plus order-free word errors (missing / spurious)."""
    ft, fh = forms(truth), forms(hyp)
    row: dict[str, Any] = {f"cer_{k}": cer(ft[k], fh[k]) for k in LEVELS}
    row |= {f"chars_{k}": len(ft[k]) for k in LEVELS}
    ref, out = Counter(ft["L3"].split()), Counter(fh["L3"].split())
    row["ref_words"] = sum(ref.values())
    row["missing"] = sorted((ref - out).elements())
    row["spurious"] = sorted((out - ref).elements())
    return row


def _weighted(rows: list[dict[str, Any]], level: str) -> float:
    chars = sum(r[f"chars_{level}"] for r in rows)
    return sum(r[f"cer_{level}"] * r[f"chars_{level}"] for r in rows) / chars if chars else 0.0


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Character-weighted CER per level, step contributions, word error rates."""
    agg: dict[str, Any] = {"n": len(rows)}
    for k in LEVELS:
        agg[k] = _weighted(rows, k)
    for name, (a, b) in STEP_NAMES.items():
        agg[name] = agg[a] - agg[b]
    words = sum(r["ref_words"] for r in rows) or 1
    agg["missing_words"] = sum(len(r["missing"]) for r in rows) / words
    agg["spurious_words"] = sum(len(r["spurious"]) for r in rows) / words
    return agg


# --------------------------------------------------------------------------- data
def direct_and_ocr_rows(
    corpus: Path, settings: Settings, only: list[str] | None = None
) -> list[dict[str, Any]]:
    """One row per scored unit of the ingested corpus (same matching as the report)."""
    m = Manifest.load(corpus / "manifest.json")
    truth = load_truth(corpus / "ground_truth.json")
    by_key = {(f.document_key, f.version): f for f in m.files}
    rows: list[dict[str, Any]] = []
    with session_scope(settings) as s:
        for key, v in s.execute(
            select(Document.document_key, DocumentVersion).join(DocumentVersion)
        ).all():
            entry = by_key.get((key, v.version_no))
            if entry is None or (only and entry.path not in only):
                continue
            units = list(
                s.scalars(select(Unit).where(Unit.version_id == v.id).order_by(Unit.ordinal))
            )
            for t in truth.get(entry.path, []):
                if t.kind == "table":
                    continue
                matched = _match(units, t.ref)
                if not matched:
                    continue
                hyp = "\n".join(unit_text(u.blocks, transcription_only=True) for u in matched)
                ref = t.text
                if entry.format in STRUCTURED:
                    ref = _leaf_values(entry.format, t.text)
                    hyp = "\n".join(x.split(": ", 1)[-1] for x in hyp.splitlines())
                paths = Counter(u.extraction_path.value for u in matched)
                has_table = any(b.get("rows") for u in matched for b in u.blocks)
                category = entry.format
                if paths.most_common(1)[0][0] == "ocr":
                    category = (
                        "scanned_page"
                        if entry.format == "pdf"
                        else "slide_image"
                        if entry.format == "pptx"
                        else "image"
                    )
                rows.append(
                    {
                        "file": entry.path,
                        "ref": t.ref.label(),
                        "format": entry.format,
                        "path": paths.most_common(1)[0][0],
                        "category": category,
                        "has_table": has_table,
                        **breakdown(ref, hyp),
                        "truth": ref,
                        "extracted": hyp,
                    }
                )
    return rows


def benchmark_rows(corpus: Path, bench_json: Path) -> list[dict[str, Any]]:
    """Per engine and image: the OCR benchmark's stored outputs, re-scored by level."""
    from eval.ocr_benchmark import _samples

    data = json.loads(bench_json.read_text("utf-8"))
    truths = {s.sid: (s.kind, s.truth) for s in _samples(corpus, dpi=150)}
    rows = []
    for engine, results in data["engines"].items():
        for r in results:
            kind, ref = truths.get(r["sample"], (r["kind"], None))
            if ref is None or r.get("error"):
                continue
            rows.append(
                {
                    "engine": engine,
                    "sample": r["sample"],
                    "category": kind,
                    "seconds": r["seconds"],
                    **breakdown(ref, r.get("text") or ""),
                }
            )
    return rows


# --------------------------------------------------------------------------- report
def _table(groups: dict[str, list[dict[str, Any]]], first: str) -> list[str]:
    lines = [
        f"| {first} | units | CER raw (L0) | CER strict (L1) | no punct (L2) | "
        "orthography-normalised (L3) | order-free (L4) | missing words | "
        "spurious words |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for k, rs in sorted(groups.items()):
        a = aggregate(rs)
        lines.append(
            f"| {k} | {a['n']} | {a['L0']:.3f} | {a['L1']:.3f} | {a['L2']:.3f} | "
            f"{a['L3']:.3f} | {a['L4']:.3f} | {a['missing_words']:.1%} | "
            f"{a['spurious_words']:.1%} |"
        )
    return lines


def _contrib(rows: list[dict[str, Any]], label: str) -> list[str]:
    a = aggregate(rows)
    total = a["L1"] or 1e-9
    lines = [
        f"**{label}** — strict CER {a['L1']:.4f} (raw, whitespace counted: {a['L0']:.4f})",
        "",
        "| source of character errors | CER points | share of strict CER |",
        "|---|---:|---:|",
        f"| whitespace / line breaks (already excluded from strict CER) | "
        f"{a['whitespace']:.4f} | - |",
    ]
    for name, label2 in (
        ("punctuation", "punctuation and symbols"),
        ("orthography", "Arabic orthographic variants (diacritics, alef/ya/ta-marbuta, tatweel)"),
        ("order", "reading order / layout (incl. table cell order)"),
    ):
        lines.append(f"| {label2} | {a[name]:.4f} | {a[name] / total:.0%} |")
    lines.append(
        f"| real character / word errors (order-free residual, L4) | {a['L4']:.4f} | "
        f"{a['L4'] / total:.0%} |"
    )
    return [*lines, ""]


def _examples(rows: list[dict[str, Any]], limit: int = 12) -> list[str]:
    out = []
    for r in sorted(rows, key=lambda r: -(len(r["missing"]) + len(r["spurious"])))[:limit]:
        if not r["missing"] and not r["spurious"]:
            continue
        out.append(
            f"* `{r['ref']}` ({r['path']}): missing {r['missing'][:15]}; "
            f"spurious {r['spurious'][:15]}"
        )
    return out


def write(
    rows: list[dict[str, Any]], bench: list[dict[str, Any]], out_dir: Path, suffix: str = ""
) -> Path:
    """Markdown + JSON."""
    direct = [r for r in rows if r["path"] == "direct"]
    ocr = [r for r in rows if r["path"] == "ocr"]
    L = [
        "# CER breakdown (Phase 2 review)",
        "",
        f"Generated {datetime.now(UTC).isoformat()}. Method: see module docstring of "
        "`eval/accuracy_breakdown.py`. All CERs are character-weighted over units; word "
        "error rates are order-free (multiset) at level L3 and divided by truth words.",
        "",
        "## 1. Direct path",
        "",
    ]
    L += _contrib(direct, "All direct-path units")
    L += _contrib([r for r in direct if r["has_table"]], "Direct-path units containing tables")
    L += _contrib([r for r in direct if not r["has_table"]], "Direct-path units without tables")
    L += ["### CER per file type, at every level", ""]
    by_fmt: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in direct:
        by_fmt[r["format"]].append(r)
    L += _table(by_fmt, "file type")
    L += ["", "### File types with more than 1 % missing or spurious words (examples)", ""]
    flagged = False
    for fmt, rs in sorted(by_fmt.items()):
        a = aggregate(rs)
        if max(a["missing_words"], a["spurious_words"]) > WORD_ERROR_THRESHOLD:
            flagged = True
            L += [
                f"**{fmt}**: missing {a['missing_words']:.1%}, spurious {a['spurious_words']:.1%}",
                "",
                *_examples(rs),
                "",
            ]
    if not flagged:
        L.append("None.")
    L += [
        "",
        "## 2. OCR path",
        "",
        "### As deployed: units ingestion routed to OCR (Nuqta-Arabic-OCR-0.8B)",
        "",
    ]
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in ocr:
        by_cat[r["category"]].append(r)
    by_cat["all OCR units"] = ocr
    L += _table(by_cat, "category")
    L += [
        "",
        *_examples(ocr),
        "",
        "### Per OCR model on the same images (OCR benchmark outputs, re-scored)",
        "",
        "Diagrams/charts have no single reading order, so their L4 (order-free) column is "
        "the meaningful one. Image regions embedded in Word files are listed as "
        "`embedded_image`.",
        "",
    ]
    by_engine_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in bench:
        by_engine_cat[f"{r['engine']} / {r['category']}"].append(r)
        if r["category"] != "diagram":
            by_engine_cat[f"{r['engine']} / ALL text images"].append(r)
    L += _table(by_engine_cat, "engine / category")
    speed: dict[str, list[float]] = defaultdict(list)
    for r in bench:
        speed[r["engine"]].append(r["seconds"])
    L += ["", "| engine | mean s/image (dev CPU) |", "|---|---:|"]
    L += [f"| {e} | {sum(v) / len(v):.1f} |" for e, v in sorted(speed.items())]
    L.append("")
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / f"cer_breakdown_{stamp}{suffix}.md"
    md.write_text("\n".join(L) + "\n", "utf-8")
    (out_dir / f"cer_breakdown_{stamp}{suffix}.json").write_text(
        json.dumps({"units": rows, "ocr_benchmark": bench}, ensure_ascii=False, indent=1), "utf-8"
    )
    return md


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    ap.add_argument("--ocr-benchmark", type=Path, default=REPORTS / "ocr_benchmark_20261130.json")
    ap.add_argument("--only", nargs="*", help="corpus paths (fast subset); report gets _subset")
    args = ap.parse_args(argv)
    rows = direct_and_ocr_rows(args.corpus, Settings(), args.only)
    bench = benchmark_rows(args.corpus, args.ocr_benchmark)
    print("report:", write(rows, bench, REPORTS, "_subset" if args.only else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
