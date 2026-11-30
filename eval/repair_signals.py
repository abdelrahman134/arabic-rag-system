"""How often each Arabic repair rule and quality signal fires, with examples.

For every PDF page of an ingested corpus, the *raw* direct text (the primary extractor's
attempt, before any repair) is re-examined with the production code:

* each repair rule of ``repair_arabic``: number of pages and of matches, and up to
  ``--examples`` before/after snippets per rule;
* the reversed-Arabic signals (marker-letter share, reversed definite article, systemic
  reversal) and the other quality signals: pages where they push the score below
  ``QUALITY_MIN_SCORE``, with a text sample for manual review.

The real-world corpus has no ground truth, so whether a firing is a false positive is
judged by reading the examples (the summary records the judgement).

Run with the environment of the corpus database, e.g. for the real-world corpus:
  POSTGRES_DB=rag_realworld python -m eval.repair_signals --label real_world
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.settings import Settings
from app.db.models import DocumentVersion, ExtractionAttempt, Unit
from app.db.session import session_scope
from app.ingestion import quality as q

REPORTS = Path(__file__).resolve().parent / "reports"
CONTEXT = 40

RULES: dict[str, Any] = {
    "split_tanween": q._SPLIT_TANWEEN,
    "percent_before_number": q._PERCENT_BEFORE,
    "arabic_comma_before_number": q._AR_COMMA_BEFORE_NUM,
    "flipped_code": q._CODE_FLIPPED,
    "period_before_number": q._PERIOD_BEFORE_NUM,
}


def _snip(text: str, start: int, end: int) -> str:
    return text[max(0, start - CONTEXT) : end + CONTEXT].replace("\n", " ⏎ ")


def rule_matches(text: str) -> dict[str, list[tuple[str, str]]]:
    """Rule -> [(before, after)] snippets for one raw page text."""
    out: dict[str, list[tuple[str, str]]] = defaultdict(list)
    if not q._AR_CHAR.search(text):
        return out
    for name, rx in RULES.items():
        for m in rx.finditer(text):
            before = _snip(text, m.start(), m.end())
            out[name].append((before, q.repair_arabic(before)[0]))
    for m in q._AR_WORD.finditer(text):
        fixed = q._fix_reversed_word(m.group(0))
        if fixed != m.group(0):
            before = _snip(text, m.start(), m.end())
            out["reversed_word"].append((before, before.replace(m.group(0), fixed)))
    for line in text.split("\n"):
        if not q._brackets_well_formed(line) and q._STRAY_BRACKET.search(line):
            out["stray_brackets"].append((line[:160], q._drop_stray_brackets(line)[0][:160]))
    return out


def build(settings: Settings, label: str) -> dict[str, Any]:
    """Collect rule and signal statistics for every PDF page."""
    pages: list[dict[str, Any]] = []
    with session_scope(settings) as s:
        rows = s.execute(
            select(DocumentVersion.file_name, Unit, ExtractionAttempt)
            .join(Unit, Unit.version_id == DocumentVersion.id)
            .join(ExtractionAttempt, ExtractionAttempt.unit_id == Unit.id)
            .where(
                Unit.unit_type == "page",
                ExtractionAttempt.engine.like("docling+%"),
                ExtractionAttempt.path == "direct",
            )
        ).all()
        for fname, unit, att in rows:
            raw = att.text or ""
            if not raw.strip():
                continue
            qa = q.assess(raw, min_score=settings.quality.min_score)
            bad, ar_words = q.reversed_words(raw)
            pages.append(
                {
                    "file": fname,
                    "page": unit.page,
                    "path_used": unit.extraction_path.value,
                    "needs_review": unit.needs_review,
                    "arabic_words": ar_words,
                    "score_raw": qa.score,
                    "reasons_raw": qa.reasons,
                    "signals": qa.signals,
                    "marker_reversed_share": round(bad / ar_words, 4) if ar_words else 0.0,
                    "repair_trustworthy": q.repair_trustworthy(raw),
                    "final_score": unit.quality_score,
                    "rules": {k: v for k, v in rule_matches(raw).items()},
                    "sample": raw[:300],
                }
            )
    return {
        "generated": datetime.now(UTC).isoformat(),
        "label": label,
        "min_score": settings.quality.min_score,
        "pages": pages,
    }


def write(rep: dict[str, Any], out_dir: Path, examples: int) -> Path:
    """Markdown + JSON."""
    pages = rep["pages"]
    thr = rep["min_score"]
    label = rep["label"]
    L = [
        f"# Arabic repair rules and quality signals: {label}",
        "",
        f"Generated {rep['generated']}. {len(pages)} PDF pages with a text layer; raw = the "
        "primary extractor's text before repairs. No ground truth: false positives are "
        "judged by reading the examples.",
        "",
        "## Repair rules",
        "",
        "| rule | pages | matches |",
        "|---|---:|---:|",
    ]
    totals: Counter[str] = Counter()
    page_counts: Counter[str] = Counter()
    for p in pages:
        for r, ms in p["rules"].items():
            totals[r] += len(ms)
            page_counts[r] += 1
    for r in [
        "reversed_word",
        "split_tanween",
        "percent_before_number",
        "arabic_comma_before_number",
        "flipped_code",
        "period_before_number",
        "stray_brackets",
    ]:
        L.append(f"| {r} | {page_counts[r]} | {totals[r]} |")
    L += ["", "### Examples (before → after)", ""]
    for r in sorted(totals):
        L += [f"**{r}**", ""]
        shown = 0
        for p in pages:
            for before, after in p["rules"].get(r, []):
                if shown >= examples:
                    break
                L += [
                    f"* `{p['file']}` p.{p['page']}",
                    "  ```",
                    f"  BEFORE: {before}",
                    f"  AFTER:  {after}",
                    "  ```",
                ]
                shown += 1
        L.append("")
    flagged = [p for p in pages if p["score_raw"] < thr]
    L += [
        "## Quality signals on raw text",
        "",
        f"Pages whose raw text scores below {thr}: {len(flagged)} of {len(pages)}.",
        "",
        "| signal | pages where it fired |",
        "|---|---:|",
    ]
    reason_counts: Counter[str] = Counter(r for p in pages for r in p["reasons_raw"])
    for reason, n in reason_counts.most_common():
        L.append(f"| {reason} | {n} |")
    L += [
        "",
        f"Systemic reversal (repair not trusted, > "
        f"{q.REPAIR_MAX_REVERSED_SHARE:.0%} marker-reversed words): "
        f"{sum(not p['repair_trustworthy'] for p in pages)} pages.",
        "",
        "### Pages below the threshold (for manual review)",
        "",
        "| file | page | raw score | reasons | path chosen | final score | review |",
        "|---|---:|---:|---|---|---:|---|",
    ]
    for p in sorted(flagged, key=lambda p: (p["file"], p["page"])):
        L.append(
            f"| {p['file']} | {p['page']} | {p['score_raw']:.2f} | "
            f"{', '.join(p['reasons_raw'])} | {p['path_used']} | "
            f"{p['final_score'] or 0:.2f} | {'yes' if p['needs_review'] else ''} |"
        )
    L += ["", "Samples of flagged pages (first 300 characters of raw text):", ""]
    for p in flagged[:12]:
        L += [
            f"* `{p['file']}` p.{p['page']}",
            "  ```",
            "  " + p["sample"].replace("\n", " ⏎ "),
            "  ```",
        ]
    L.append("")
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / f"repair_signals_{label}_{stamp}.md"
    md.write_text("\n".join(L) + "\n", "utf-8")
    (out_dir / f"repair_signals_{label}_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=1, default=str), "utf-8"
    )
    return md


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--label", default="real_world")
    ap.add_argument("--examples", type=int, default=3)
    args = ap.parse_args(argv)
    print("report:", write(build(Settings(), args.label), REPORTS, args.examples))
    return 0


if __name__ == "__main__":
    sys.exit(main())
