"""Phase 2 ingestion report: extraction accuracy measured against the corpus ground truth.

Reads the ingested database (units, attempts, chunks, tables, runs) and compares with
``ground_truth.json``/``manifest.json``:
  * expected vs actual status per file (with reasons);
  * CER/WER per unit, aggregated per file type and per extraction path;
  * CER of EVERY extraction attempt (direct, repaired, second extractor, OCR) on the same
    units, so paths can be compared like-for-like;
  * worst 10 units with truth vs extracted samples;
  * fact recovery (text-layer and OCR-only facts) in the final unit text;
  * per-unit quality scores, OCR/vision spot checks, stage timings, LLM usage.

Run after ingesting the corpus:
  python -m eval.extraction_report --corpus eval/corpus
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.settings import Settings
from app.db.models import (
    Chunk,
    ChunkKind,
    Document,
    DocumentVersion,
    ExtractionAttempt,
    IngestJob,
    IngestRun,
    TableRecord,
    Unit,
)
from app.db.session import session_scope
from app.evaluation.dataset import SourceRef
from app.ingestion.stages.quality import IMAGE_LABEL, VISION_LABEL
from eval.generate_corpus.manifest import FileEntry, Manifest
from eval.generate_corpus.truth import load_truth
from eval.generate_corpus.verify import tokens_present
from eval.metrics import scores

REPORTS = Path(__file__).resolve().parent / "reports"


def unit_text(blocks: list[dict[str, Any]], *, transcription_only: bool = False) -> str:
    """Plain text of a unit's final blocks (tables row-wise, image OCR/vision text included).

    ``transcription_only`` drops vision descriptions and the image labels: CER measures
    text transcription, and descriptions are free text (reported as spot checks).
    """
    parts = []
    for b in blocks:
        if b.get("rows"):
            parts += [" ".join(c for c in r if c) for r in b["rows"]]
        elif b.get("text"):
            text = b["text"]
            if transcription_only:
                for label in VISION_LABEL.values():
                    text = text.split(label)[0]
                for label in IMAGE_LABEL.values():
                    text = text.replace(label, "")
            parts.append(text.strip())
    return "\n".join(p for p in parts if p.strip())


def _match(units: list[Unit], ref: SourceRef) -> list[Unit]:
    if ref.page is not None:
        return [u for u in units if u.page == ref.page and u.unit_type.value == "page"]
    if ref.slide is not None:
        return [u for u in units if u.slide == ref.slide]
    if ref.sheet is not None:
        return [u for u in units if u.sheet == ref.sheet]
    if ref.section is not None:
        last = ref.section.split(" > ")[-1]
        return [u for u in units if u.heading_path and u.heading_path.split(" > ")[-1] == last]
    return list(units)


def _leaf_values(fmt: str, text: str) -> str:
    """Values only, for structured formats (JSON/XML).

    The ground truth of a JSON/XML file is its raw source, while ingestion deliberately
    flattens it to ``path: value`` lines; comparing syntax characters would measure the
    format, not extraction. Both sides are reduced to their leaf values in document order.
    """
    if fmt == "json":
        try:
            data = json.loads(text)
        except ValueError:
            return "\n".join(line.split(": ", 1)[-1] for line in text.splitlines())
        out: list[str] = []

        def walk(x: Any) -> None:
            if isinstance(x, dict):
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
            elif x is not None:
                out.append(str(x))

        walk(data)
        return "\n".join(out)
    if fmt == "xml":
        try:
            import xml.etree.ElementTree as ET

            root = ET.fromstring(text.encode("utf-8"))
        except ET.ParseError:
            return "\n".join(line.split(": ", 1)[-1] for line in text.splitlines())
        vals: list[str] = []
        for el in root.iter():
            vals += [str(v) for v in el.attrib.values()]
            if el.text and el.text.strip():
                vals.append(el.text.strip())
        return "\n".join(vals)
    return text


STRUCTURED = {"json", "xml"}


def build(corpus: Path, settings: Settings, only: list[str] | None = None) -> dict[str, Any]:
    """Collect every number in the report."""
    m = Manifest.load(corpus / "manifest.json")
    truth = load_truth(corpus / "ground_truth.json")
    by_key = {(f.document_key, f.version): f for f in m.files}
    rep: dict[str, Any] = {
        "generated": datetime.now(UTC).isoformat(),
        "files": [],
        "units": [],
        "attempts": [],
        "facts": [],
        "hardware": "dev CPU (4 cores, 15 GB RAM); see docs/GPU_REMEASURE.md",
    }
    with session_scope(settings) as s:
        rows = s.execute(select(Document.document_key, DocumentVersion).join(DocumentVersion)).all()
        for key, v in rows:
            entry: FileEntry | None = by_key.get((key, v.version_no))
            if entry is None or (only and entry.path not in only):
                continue
            units = s.scalars(
                select(Unit).where(Unit.version_id == v.id).order_by(Unit.ordinal)
            ).all()
            job = s.scalar(select(IngestJob).where(IngestJob.version_id == v.id))
            n_chunks = (
                s.query(Chunk)
                .filter(Chunk.version_id == v.id, Chunk.kind == ChunkKind.CHILD)
                .count()
            )
            rep["files"].append(
                {
                    "path": entry.path,
                    "format": entry.format,
                    "expected": entry.expected_status,
                    "actual": v.status.value,
                    "reason": v.status_reason,
                    "units": len(units),
                    "needs_review_units": sum(u.needs_review for u in units),
                    "chunks": n_chunks,
                    "tables": s.query(TableRecord).filter(TableRecord.version_id == v.id).count(),
                    "timings_ms": job.timings_ms if job else {},
                    "enrichment": {
                        k: v.enrichment.get(k)
                        for k in ("summary_status", "chunk_descriptions", "error")
                    },
                }
            )
            for u in units:
                rep["units"].append(
                    {
                        "path": entry.path,
                        "ordinal": u.ordinal,
                        "type": u.unit_type.value,
                        "page": u.page,
                        "slide": u.slide,
                        "sheet": u.sheet,
                        "heading": u.heading_path,
                        "path_used": u.extraction_path.value,
                        "quality": u.quality_score,
                        "needs_review": u.needs_review,
                        "reasons": (u.quality_flags or {}).get("quality", {}).get("reasons", []),
                        "repairs": (u.quality_flags or {}).get("repairs", 0),
                        "text_sample": unit_text(u.blocks)[:300],
                    }
                )
            for t in truth.get(entry.path, []):
                if t.kind == "table":
                    continue  # tables are measured by SQL reproduction (tables_check)
                matched = _match(list(units), t.ref)
                if not matched:
                    rep.setdefault("unmatched_truth", []).append(t.ref.label())
                    continue
                hyp = "\n".join(unit_text(u.blocks, transcription_only=True) for u in matched)
                ref_text = t.text
                if entry.format in STRUCTURED:
                    ref_text = _leaf_values(entry.format, t.text)
                    hyp = "\n".join(line.split(": ", 1)[-1] for line in hyp.splitlines())
                paths = Counter(u.extraction_path.value for u in matched)
                rep["units_scored"] = rep.get("units_scored", 0) + 1
                row = {
                    "path": entry.path,
                    "format": entry.format,
                    "ref": t.ref.label(),
                    "truth_kind": t.kind,
                    "path_used": paths.most_common(1)[0][0],
                    **scores(ref_text, hyp),
                    "truth_sample": ref_text[:200],
                    "extracted_sample": hyp[:200],
                }
                rep.setdefault("cer_rows", []).append(row)
                for u in matched:
                    if len(matched) > 1:
                        continue
                    for a in s.scalars(
                        select(ExtractionAttempt).where(ExtractionAttempt.unit_id == u.id)
                    ):
                        if not a.text:
                            continue
                        scope = (a.quality_flags or {}).get("scope", "unit")
                        hyp_a = a.text
                        if entry.format in STRUCTURED:
                            hyp_a = "\n".join(x.split(": ", 1)[-1] for x in hyp_a.splitlines())
                        rep["attempts"].append(
                            {
                                "path": entry.path,
                                "ref": t.ref.label(),
                                "attempt": a.path.value,
                                "engine": a.engine,
                                "chosen": a.chosen,
                                "ms": a.duration_ms,
                                "scope": scope,
                                "truth_kind": t.kind,
                                # CER is comparable only when the attempt covers the same text
                                # as the truth: whole-unit attempts, or an image that is the
                                # whole unit. Vision output is a description, never CER-scored.
                                "cer_valid": a.path.value != "vision"
                                and (scope == "unit" or t.kind == "pixels"),
                                **scores(ref_text, hyp_a),
                            }
                        )
            final = "\n".join(unit_text(u.blocks) for u in units)
            for pl in entry.placements:
                if pl.check == "unreadable":
                    continue
                scoped = _match(list(units), pl.ref) or list(units)
                text = "\n".join(unit_text(u.blocks) for u in scoped)
                rep["facts"].append(
                    {
                        "path": entry.path,
                        "fact": pl.fact_id,
                        "check": pl.check,
                        "found": tokens_present(pl.evidence, text),
                        "found_anywhere": tokens_present(pl.evidence, final),
                    }
                )
        run = s.scalars(select(IngestRun).order_by(IngestRun.started_at.desc())).first()
        rep["run_totals"] = (run.stats or {}).get("totals", {}) if run else {}
    return rep


def _agg(rows: list[dict[str, Any]], key: str) -> list[tuple[str, dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[str(r[key])].append(r)
    out = []
    for k, rs in sorted(groups.items()):
        chars = sum(r["ref_chars"] for r in rs) or 1
        out.append(
            (
                k,
                {
                    "n": len(rs),
                    "cer": sum(r["cer"] * r["ref_chars"] for r in rs) / chars,
                    "cer_norm": sum(r["cer_norm"] * r["ref_chars"] for r in rs) / chars,
                    "wer": statistics.mean(r["wer"] for r in rs),
                    "recall": statistics.mean(r["word_recall_norm"] for r in rs),
                },
            )
        )
    return out


def write(rep: dict[str, Any], out_dir: Path, suffix: str = "") -> Path:
    """Markdown + JSON."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    L: list[str] = [
        "# Phase 2 ingestion report (synthetic corpus)",
        "",
        f"Generated {rep['generated']}. Hardware: {rep['hardware']}.",
        "",
    ]
    files = rep["files"]
    ok = [
        f
        for f in files
        if f["actual"] == f["expected"]
        or (f["expected"] == "ready" and f["actual"] == "needs_review")
    ]
    L += [
        "## 1. Status per file",
        "",
        f"{len(files)} files: "
        + ", ".join(f"{k} {v}" for k, v in Counter(f["actual"] for f in files).items()),
        f"Matches expectation (needs_review counts only when justified below): "
        f"{sum(f['actual'] == f['expected'] for f in files)}/{len(files)}",
        "",
        "| file | expected | actual | units | review units | chunks | tables | reason |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    for f in sorted(files, key=lambda f: (f["actual"] == f["expected"], f["path"])):
        L.append(
            f"| {f['path']} | {f['expected']} | **{f['actual']}** | {f['units']} | "
            f"{f['needs_review_units']} | {f['chunks']} | {f['tables']} | "
            f"{(f['reason'] or '')[:90]} |"
        )
    del ok
    rows = rep.get("cer_rows", [])
    L += [
        "",
        "## 2. Extraction accuracy (CER/WER against ground truth)",
        "",
        "Strict CER keeps diacritics, digits and punctuation; normalised CER applies the §6 "
        "search normalisation. Vision descriptions are excluded from CER (free text). "
        "CER is weighted by reference characters; WER and recall are per-unit means. "
        "CER/WER are order-sensitive: for charts, org charts "
        "and tables drawn as images there is no single correct reading order, so the "
        "order-insensitive word recall is the better signal there. JSON/XML are compared "
        "on leaf values (ingestion flattens them to `path: value` lines by design).",
        "",
        "### By file type",
        "",
        "| type | units | CER | CER norm | WER | word recall |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for k, a in _agg(rows, "format"):
        L.append(
            f"| {k} | {a['n']} | {a['cer']:.3f} | {a['cer_norm']:.3f} | {a['wer']:.3f} | "
            f"{a['recall']:.3f} |"
        )
    L += [
        "",
        "### By extraction path actually used",
        "",
        "| path | units | CER | CER norm | WER | word recall |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for k, a in _agg(rows, "path_used"):
        L.append(
            f"| {k} | {a['n']} | {a['cer']:.3f} | {a['cer_norm']:.3f} | {a['wer']:.3f} | "
            f"{a['recall']:.3f} |"
        )
    att = rep["attempts"]
    if att:
        L += [
            "",
            "### Every attempt on the same units (path comparison)",
            "",
            "All attempts are stored, chosen or not, so each extractor is scored on the same "
            "units. CER is shown only where the attempt covers the same text as the truth "
            "(whole-unit attempts, or OCR of an image that *is* the unit). OCR of one image "
            "inside a larger unit is scored by word precision (share of OCR words that are "
            "in the unit truth: misreads and hallucinations lower it). Vision output is a "
            "description, scored only by recall of truth words.",
            "",
            "| attempt | engine | scope | units | CER | CER norm | word recall "
            "| word precision | mean s | chosen |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in att:
            groups[(r["attempt"], r["engine"], r["scope"])].append(r)
        for (path, engine, scope), rs in sorted(groups.items()):
            valid = [r for r in rs if r["cer_valid"]]
            chars = sum(r["ref_chars"] for r in valid) or 1
            cer_s = (
                f"{sum(r['cer'] * r['ref_chars'] for r in valid) / chars:.3f}" if valid else "n/a"
            )
            cern_s = (
                f"{sum(r['cer_norm'] * r['ref_chars'] for r in valid) / chars:.3f}"
                if valid
                else "n/a"
            )
            L.append(
                f"| {path} | {engine} | {scope} | {len(rs)} | {cer_s} | {cern_s} | "
                f"{statistics.mean(r['word_recall_norm'] for r in rs):.3f} | "
                f"{statistics.mean(r['word_precision_norm'] for r in rs):.3f} | "
                f"{statistics.mean(r['ms'] for r in rs) / 1000:.1f} | "
                f"{sum(r['chosen'] for r in rs)} |"
            )
    worst = sorted(rows, key=lambda r: r["cer"], reverse=True)[:10]
    L += ["", "## 3. Worst 10 pages/units by CER", ""]
    for r in worst:
        L += [
            f"**{r['ref']}** ({r['format']}, path `{r['path_used']}`) CER {r['cer']:.3f}, "
            f"normalised {r['cer_norm']:.3f}, word recall {r['word_recall_norm']:.3f}",
            "",
            "```",
            "TRUTH:     " + r["truth_sample"].replace("\n", " ⏎ "),
            "EXTRACTED: " + r["extracted_sample"].replace("\n", " ⏎ "),
            "```",
            "",
        ]
    facts = rep["facts"]
    by_check = defaultdict(list)
    for f in facts:
        by_check[f["check"]].append(f)
    L += [
        "## 4. Fact recovery in final unit text",
        "",
        "| fact placement | found in its unit | found anywhere in file |",
        "|---|---:|---:|",
    ]
    for check, fs in sorted(by_check.items()):
        L.append(
            f"| {check} | {sum(f['found'] for f in fs)}/{len(fs)} | "
            f"{sum(f['found_anywhere'] for f in fs)}/{len(fs)} |"
        )
    missed = [f for f in facts if not f["found_anywhere"]]
    if missed:
        L += ["", "Missed facts: " + ", ".join(f"{f['fact']} ({f['path']})" for f in missed)]
    L += [
        "",
        "## 5. Quality score per unit",
        "",
        "| file | unit | path | score | review | repairs | reasons |",
        "|---|---|---|---:|---|---:|---|",
    ]
    for u in rep["units"]:
        loc = (
            f"p.{u['page']}"
            if u["page"]
            else f"slide {u['slide']}"
            if u["slide"]
            else f"sheet {u['sheet']}"
            if u["sheet"]
            else (u["heading"] or "-")[:40]
        )
        L.append(
            f"| {u['path']} | {loc} | {u['path_used']} | {u['quality'] or 0:.2f} | "
            f"{'yes' if u['needs_review'] else ''} | {u['repairs'] or ''} | "
            f"{', '.join(u['reasons'])[:60]} |"
        )
    L += ["", "## 6. Spot checks: image-only slides, scans, images (final text)", ""]
    for u in rep["units"]:
        if u["path_used"] in ("ocr", "vision") or u["path"].startswith("images/"):
            L += [
                f"**{u['path']} {u['page'] or u['slide'] or ''}** ({u['path_used']})",
                "",
                "```",
                u["text_sample"],
                "```",
                "",
            ]
    stage_ms: dict[str, list[int]] = defaultdict(list)
    for f in files:
        for k, v in (f["timings_ms"] or {}).items():
            stage_ms[k].append(v)
    L += [
        "## 7. Stage timings (CPU, whole corpus)",
        "",
        "| stage | total s | max s (file) |",
        "|---|---:|---:|",
    ]
    for k, vs in stage_ms.items():
        L.append(f"| {k} | {sum(vs) / 1000:.1f} | {max(vs) / 1000:.1f} |")
    totals = rep.get("run_totals", {})
    L += [
        "",
        "## 8. Run totals (incl. LLM usage)",
        "",
        "```",
        json.dumps(totals, ensure_ascii=False, indent=1),
        "```",
        "",
    ]
    L += [
        "## 9. Appendix: CER/WER of every scored page/unit",
        "",
        "| file | unit | type | path | CER | CER norm | WER | WER norm | word recall |",
        "|---|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in sorted(rows, key=lambda r: (r["path"], r["ref"])):
        L.append(
            f"| {r['path']} | {r['ref'].removeprefix(r['path']).strip() or '-'} | "
            f"{r['format']} | {r['path_used']} | {r['cer']:.3f} | {r['cer_norm']:.3f} | "
            f"{r['wer']:.3f} | {r['wer_norm']:.3f} | {r['word_recall_norm']:.3f} |"
        )
    L.append("")
    md = out_dir / f"phase2_ingestion_{stamp}{suffix}.md"
    md.write_text("\n".join(L) + "\n", "utf-8")
    (out_dir / f"phase2_ingestion_{stamp}{suffix}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=1, default=str), "utf-8"
    )
    return md


def _group2(rows: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    g: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        g[(r["attempt"], r["engine"])].append(r)
    return g


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    ap.add_argument("--only", nargs="*", help="corpus paths (fast subset); report gets _subset")
    args = ap.parse_args(argv)
    rep = build(args.corpus, Settings(), args.only)
    print(f"report: {write(rep, REPORTS, '_subset' if args.only else '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
