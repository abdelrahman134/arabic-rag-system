"""Qualitative extraction report for the real-world public files (no ground truth).

Reads the database the real-world files were ingested into (a separate database, see
``make real-world``) and writes, per file: status and reason, pages used, extraction paths,
units flagged for review with reasons, quality score, repairs, tables, residual defect
signals in the final text, and sample outputs (beginning of the document, every OCR /
vision unit up to a limit, the first table). Nothing here is scored: the samples are for
a human to judge.

Run: ``python -m eval.real_world.report``
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select

from app.core.settings import Settings
from app.db.models import Chunk, ChunkKind, DocumentVersion, IngestJob, TableRecord, Unit
from app.db.session import session_scope
from app.ingestion.quality import assess, reversed_words
from eval.extraction_report import unit_text

HERE = Path(__file__).resolve().parent
REPORTS = HERE.parent / "reports"
SAMPLE_CHARS = 500
MAX_IMAGE_SAMPLES = 2


def _loc(u: Unit) -> str:
    if u.page:
        return f"p.{u.page}"
    if u.slide:
        return f"slide {u.slide}"
    if u.sheet:
        return f"sheet {u.sheet}"
    return (u.heading_path or "-")[:50]


def build(settings: Settings) -> dict[str, Any]:
    """Collect per-file facts and samples."""
    sources = {
        e["id"]: e for e in yaml.safe_load((HERE / "sources.yaml").read_text("utf-8"))["files"]
    }
    lock = json.loads((HERE / "sources.lock.json").read_text("utf-8"))
    files: list[dict[str, Any]] = []
    with session_scope(settings) as s:
        for v in s.scalars(select(DocumentVersion).order_by(DocumentVersion.file_name)):
            sid = v.file_name.rsplit(".", 1)[0]
            src = sources.get(sid, {})
            units = list(
                s.scalars(select(Unit).where(Unit.version_id == v.id).order_by(Unit.ordinal))
            )
            job = s.scalar(select(IngestJob).where(IngestJob.version_id == v.id))
            tables = list(s.scalars(select(TableRecord).where(TableRecord.version_id == v.id)))
            n_chunks = (
                s.query(Chunk)
                .filter(Chunk.version_id == v.id, Chunk.kind == ChunkKind.CHILD)
                .count()
            )
            full = "\n".join(unit_text(u.blocks) for u in units)
            rev, ar_words = reversed_words(full)
            q = assess(full) if full.strip() else None
            samples: list[dict[str, str]] = []
            if units:
                samples.append(
                    {
                        "where": f"start ({_loc(units[0])}, {units[0].extraction_path.value})",
                        "text": unit_text(units[0].blocks)[:SAMPLE_CHARS],
                    }
                )
            image_units = [
                u
                for u in units
                if u.extraction_path.value in ("ocr", "vision")
                or any(b.get("kind") == "image" and b.get("text") for b in u.blocks)
            ]
            for u in image_units[:MAX_IMAGE_SAMPLES]:
                if units and u is units[0]:
                    continue
                samples.append(
                    {
                        "where": f"{_loc(u)} ({u.extraction_path.value})",
                        "text": unit_text(u.blocks)[:SAMPLE_CHARS],
                    }
                )
            table_sample = None
            for u in units:
                for b in u.blocks:
                    if b.get("rows"):
                        table_sample = {
                            "where": _loc(u),
                            "rows": [r[:8] for r in b["rows"][:6]],
                            "shape": f"{len(b['rows'])} rows x "
                            f"{max(len(r) for r in b['rows'])} cols",
                        }
                        break
                if table_sample:
                    break
            files.append(
                {
                    "id": sid,
                    "file": v.file_name,
                    # files dropped into files/ without a sources.yaml entry are reported
                    # too; they have no public URL, so nothing about them is committed
                    "kind": src.get("kind", "owner-supplied"),
                    "publisher": src.get("publisher", "owner-supplied (no public URL)"),
                    "licence": src.get("licence", "not committed"),
                    "url": src.get("url", ""),
                    "sha256": lock.get(sid, {}).get("sha256", v.sha256),
                    "pages_total": lock.get(sid, {}).get("pages_total"),
                    "pages_used": lock.get(sid, {}).get("pages_used"),
                    "status": v.status.value,
                    "reason": v.status_reason,
                    "languages": v.languages,
                    "units": len(units),
                    "paths": dict(Counter(u.extraction_path.value for u in units)),
                    "review": [
                        {
                            "where": _loc(u),
                            "reasons": (u.quality_flags or {})
                            .get("quality", {})
                            .get("reasons", []),
                        }
                        for u in units
                        if u.needs_review
                    ],
                    "quality_mean": round(statistics.mean(u.quality_score or 0 for u in units), 3)
                    if units
                    else None,
                    "repairs": sum((u.quality_flags or {}).get("repairs", 0) for u in units),
                    "chunks": n_chunks,
                    "tables": [
                        {
                            "name": t.duckdb_table,
                            "rows": t.row_count,
                            "columns": [c.get("name") for c in t.columns][:10],
                        }
                        for t in tables
                    ],
                    "residual": {
                        "reversed_word_share": round(rev / ar_words, 4) if ar_words else 0.0,
                        "arabic_words": ar_words,
                        "signals": q.signals if q else {},
                    },
                    "timings_s": {
                        k: round(ms / 1000, 1)
                        for k, ms in ((job.timings_ms if job else {}) or {}).items()
                    },
                    "samples": samples,
                    "table_sample": table_sample,
                }
            )
    return {
        "generated": datetime.now(UTC).isoformat(),
        "files": files,
        "missing": sorted(set(sources) - {f["id"] for f in files}),
    }


def write(rep: dict[str, Any], out_dir: Path) -> Path:
    """Markdown + JSON report."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    files = rep["files"]
    L = [
        "# Real-world extraction report (qualitative, no ground truth)",
        "",
        f"Generated {rep['generated']} on the dev CPU. Files, URLs and licences: "
        "`eval/real_world/sources.yaml`; hashes: `sources.lock.json`. Long PDFs were cut to "
        "their first pages (column *pages*).",
        "",
        "Status counts: "
        + ", ".join(f"{k} {v}" for k, v in Counter(f["status"] for f in files).items()),
        "",
    ]
    if rep["missing"]:
        L += [
            "Listed but not ingested (download failed or not run): " + ", ".join(rep["missing"]),
            "",
        ]
    L += [
        "## Overview",
        "",
        "| file | kind | status | pages | units | paths | review | quality | repairs | "
        "tables | chunks | reversed words | total s |",
        "|---|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for f in files:
        pages = f"{f['pages_used']}/{f['pages_total']}" if f["pages_total"] else ""
        paths = ", ".join(f"{k} {v}" for k, v in sorted(f["paths"].items()))
        L.append(
            f"| {f['file']} | {f['kind']} | **{f['status']}** | {pages} | {f['units']} | "
            f"{paths} | {len(f['review'])} | {f['quality_mean'] or 0:.2f} | "
            f"{f['repairs']} | {len(f['tables'])} | {f['chunks']} | "
            f"{f['residual']['reversed_word_share']:.1%} | "
            f"{sum(f['timings_s'].values()):.0f} |"
        )
    L += ["", "## Failures and units needing review", ""]
    any_issue = False
    for f in files:
        if f["status"] == "failed" or f["review"]:
            any_issue = True
            L.append(f"* **{f['file']}** ({f['status']}): {f['reason'] or ''}")
            for r in f["review"][:10]:
                L.append(f"  * {r['where']}: {', '.join(r['reasons']) or 'low quality'}")
    if not any_issue:
        L.append("None.")
    L += ["", "## Per-file samples", ""]
    for f in files:
        L += [
            f"### {f['file']}",
            "",
            f"{f['publisher']} — {f['licence']}  ",
            f"<{f['url']}>  " if f["url"] else "",
            f"languages: {', '.join(f['languages'] or [])}; signals: "
            + ", ".join(f"{k}={v}" for k, v in f["residual"]["signals"].items()),
            "",
        ]
        for smp in f["samples"]:
            L += [f"*{smp['where']}*", "", "```", smp["text"], "```", ""]
        if f["table_sample"]:
            t = f["table_sample"]
            L += [f"*first table ({t['where']}, {t['shape']})*", "", "```"]
            L += [" | ".join(c[:25] for c in r) for r in t["rows"]]
            L += ["```", ""]
        for t in f["tables"][:3]:
            L.append(
                f"* DuckDB `{t['name']}`: {t['rows']} rows; columns "
                + ", ".join(str(c) for c in t["columns"])
            )
        L.append("")
    md = out_dir / f"real_world_extraction_{stamp}.md"
    md.write_text("\n".join(L) + "\n", "utf-8")
    (out_dir / f"real_world_extraction_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=1, default=str), "utf-8"
    )
    return md


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=REPORTS)
    args = ap.parse_args(argv)
    print("report:", write(build(Settings()), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
