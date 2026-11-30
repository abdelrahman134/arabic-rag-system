"""Compare OCR engines on every pixel-only unit of the synthetic corpus.

Samples: scanned PDF pages (rendered at OCR_RENDER_DPI), image-only slides (the slide's
picture), images embedded in Word, and standalone images. Ground truth is the exact
text drawn (``ground_truth.json``). Diagrams/charts are reported separately: their truth
is only their labels, and they are meant for the vision path.

Run: ``python -m eval.ocr_benchmark --corpus eval/corpus --engines tesseract,rapidocr,nuqta``
Writes eval/reports/ocr_benchmark_<date>.{md,json}.
"""

from __future__ import annotations

import argparse
import io
import json
import statistics
import sys
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from PIL import Image
from pptx import Presentation

from app.core.settings import Settings
from app.ingestion.ocr import build_ocr
from eval.generate_corpus.manifest import Manifest
from eval.generate_corpus.truth import load_truth
from eval.generate_corpus.verify import normalize, tokens_present
from eval.metrics import scores

REPORTS = Path(__file__).resolve().parent / "reports"
DIAGRAMS = {"images/org_chart.png", "images/incidents_by_quarter_2025.png"}


@dataclass
class Sample:
    """One image with its ground truth."""

    sid: str
    kind: str  # scanned_page | slide_image | embedded_image | image | diagram
    image: Image.Image
    truth: str
    evidence: list[str]


def _samples(corpus: Path, dpi: int) -> list[Sample]:
    truth = load_truth(corpus / "ground_truth.json")
    m = Manifest.load(corpus / "manifest.json")
    out: list[Sample] = []
    for entry in m.files:
        units = [u for u in truth.get(entry.path, []) if u.kind in ("pixels", "mixed")]
        ev_by_ref = {}
        for pl in entry.placements:
            if pl.check == "ocr_only":
                ev_by_ref.setdefault(pl.ref.model_dump_json(), []).append(pl.evidence)
        for u in units:
            evidence = ev_by_ref.get(u.ref.model_dump_json(), [])
            path = corpus / entry.path
            if entry.format == "pdf" and u.kind == "pixels":
                pdf = pdfium.PdfDocument(str(path))
                img = pdf[u.ref.page - 1].render(scale=dpi / 72).to_pil()  # type: ignore[operator]
                out.append(
                    Sample(f"{entry.path} p.{u.ref.page}", "scanned_page", img, u.text, evidence)
                )
            elif entry.format == "pptx" and u.kind == "pixels":
                slide = Presentation(str(path)).slides[u.ref.slide - 1]  # type: ignore[operator]
                pic = next(s for s in slide.shapes if s.shape_type == 13)
                out.append(
                    Sample(
                        f"{entry.path} slide {u.ref.slide}",
                        "slide_image",
                        Image.open(io.BytesIO(pic.image.blob)),
                        u.text,
                        evidence,
                    )
                )
            elif entry.format == "docx" and u.kind == "mixed":
                with zipfile.ZipFile(path) as z:
                    media = [n for n in z.namelist() if n.startswith("word/media/")]
                    img = Image.open(io.BytesIO(z.read(media[0])))
                drawn = [t for t in u.text.split("\n") if "40" in t or "متطلبات التدريب" in t]
                out.append(
                    Sample(f"{entry.path} image", "embedded_image", img, "\n".join(drawn), evidence)
                )
            elif entry.format in ("png", "jpg", "tiff"):
                kind = "diagram" if entry.path in DIAGRAMS else "image"
                out.append(Sample(entry.path, kind, Image.open(path), u.text, evidence))
    return out


def run(corpus: Path, engines: list[str], settings: Settings) -> dict[str, Any]:
    """Run every engine on every sample."""
    samples = _samples(corpus, settings.ocr.render_dpi)
    results: dict[str, Any] = {
        "generated": datetime.now(UTC).isoformat(),
        "engines": {},
        "samples": [s.sid for s in samples],
        "hardware": "CPU only (dev machine, 4 cores) - see GPU_REMEASURE",
    }
    for name in engines:
        engine = build_ocr(settings, name)
        rows = []
        for s in samples:
            try:
                r = engine.read(s.image)
                text, secs, err = r.text, r.seconds, None
            except Exception as exc:  # report, never hide
                text, secs, err = "", 0.0, f"{type(exc).__name__}: {exc}"
            found = [
                e for e in s.evidence if normalize(e) in normalize(text) or tokens_present(e, text)
            ]
            rows.append(
                {
                    "sample": s.sid,
                    "kind": s.kind,
                    "seconds": round(secs, 2),
                    **scores(s.truth, text),
                    "facts": len(s.evidence),
                    "facts_found": len(found),
                    "error": err,
                    "text": text,
                }
            )
            print(
                f"{name:10} {s.sid:55} cer={rows[-1]['cer']:.3f} "
                f"facts={len(found)}/{len(s.evidence)} {secs:.1f}s",
                flush=True,
            )
        results["engines"][engine.name] = rows
    return results


def _summary(rows: list[dict[str, Any]], kinds: set[str]) -> dict[str, float]:
    sel = [r for r in rows if r["kind"] in kinds and not r["error"]]
    if not sel:
        return {}
    chars = sum(r["ref_chars"] for r in sel)
    return {
        "n": len(sel),
        "cer_micro": round(sum(r["cer"] * r["ref_chars"] for r in sel) / chars, 4),
        "cer_norm_micro": round(sum(r["cer_norm"] * r["ref_chars"] for r in sel) / chars, 4),
        "wer_mean": round(statistics.mean(r["wer"] for r in sel), 4),
        "word_recall_norm_mean": round(statistics.mean(r["word_recall_norm"] for r in sel), 4),
        "facts": f"{sum(r['facts_found'] for r in sel)}/{sum(r['facts'] for r in sel)}",
        "s_per_image_mean": round(statistics.mean(r["seconds"] for r in sel), 2),
    }


def write_report(results: dict[str, Any], out_dir: Path) -> Path:
    """Markdown + JSON report."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    text_kinds = {"scanned_page", "slide_image", "embedded_image", "image"}
    lines = [
        "# OCR benchmark (synthetic corpus)",
        "",
        f"Generated {results['generated']}. Hardware: {results['hardware']}.",
        "",
        "CER = character edit distance / reference length on the strict form (diacritics, "
        "digits and punctuation kept; whitespace collapsed). `cer_norm` uses the §6 search "
        "normalisation. Facts = OCR-only facts whose evidence appears in the output.",
        "",
        "## Text images (scanned pages, image-only slides, embedded and standalone images)",
        "",
        "| engine | n | CER | CER (normalised) | WER | word recall | facts | s/image |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, rows in results["engines"].items():
        s = _summary(rows, text_kinds)
        if s:
            lines.append(
                f"| {name} | {s['n']} | {s['cer_micro']:.3f} | {s['cer_norm_micro']:.3f}"
                f" | {s['wer_mean']:.3f} | {s['word_recall_norm_mean']:.3f} | "
                f"{s['facts']} | {s['s_per_image_mean']:.1f} |"
            )
    lines += [
        "",
        "## Diagrams and charts (labels only; the vision path describes them)",
        "",
        "| engine | n | CER | word recall | facts |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, rows in results["engines"].items():
        s = _summary(rows, {"diagram"})
        if s:
            lines.append(
                f"| {name} | {s['n']} | {s['cer_micro']:.3f} | "
                f"{s['word_recall_norm_mean']:.3f} | {s['facts']} |"
            )
    lines += [
        "",
        "## Per sample",
        "",
        "| engine | sample | kind | CER | facts | s | error |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for name, rows in results["engines"].items():
        for r in rows:
            lines.append(
                f"| {name} | {r['sample']} | {r['kind']} | {r['cer']:.3f} | "
                f"{r['facts_found']}/{r['facts']} | {r['seconds']:.1f} | "
                f"{r['error'] or ''} |"
            )
    lines += ["", "## Sample outputs (first 300 characters)", ""]
    for name, rows in results["engines"].items():
        for r in rows[:4]:
            lines += [f"**{name} - {r['sample']}**", "", "```", r["text"][:300], "```", ""]
    md = out_dir / f"ocr_benchmark_{stamp}.md"
    md.write_text("\n".join(lines) + "\n", "utf-8")
    (out_dir / f"ocr_benchmark_{stamp}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), "utf-8"
    )
    return md


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    ap.add_argument("--engines", default="tesseract,rapidocr,nuqta")
    args = ap.parse_args(argv)
    results = run(args.corpus, args.engines.split(","), Settings())
    print(f"report: {write_report(results, REPORTS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
