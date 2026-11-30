"""Do the quality checks catch bad text? (Phase 2 review question 3.)

Takes real text-layer PDF pages of the ingested synthetic corpus, damages their direct
text in several ways, and runs the production ``QualityStage`` on them. It does not
reimplement any scoring, so the result is what ingestion would do. Three scenarios per
damaged page:

  A  real fallbacks    - the damaged text is what the primary extractor returned; the
                         second extractors read the real PDF and page OCR is available.
  B  text layer bad    - the second extractors return the same damage (as when the PDF's
                         text layer itself is broken); page OCR (real Nuqta) must recover.
  C  nothing usable    - as B, and OCR also returns damaged text: the unit must end up
                         needs_review.

Everything runs inside one transaction that is rolled back: the database is unchanged.

Run (from backend/, after ingesting the corpus):
  python -m eval.quality_damage_check --corpus ../eval/corpus
"""

from __future__ import annotations

import argparse
import codecs
import hashlib
import json
import random
import re
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.models import DocumentVersion, Unit
from app.db.session import get_engine
from app.ingestion.factory import _ocr
from app.ingestion.ocr import OCRResult
from app.ingestion.pipeline import StageContext
from app.ingestion.quality import assess
from app.ingestion.stages.quality import PARSED_KEY, QualityStage, _plain
from app.services.storage import LocalStorage
from eval.accuracy_breakdown import breakdown
from eval.extraction_report import unit_text
from eval.generate_corpus.truth import load_truth
from eval.metrics import scores

REPORTS = Path(__file__).resolve().parent / "reports"
PAGES = [  # (file name, page): Arabic prose, a table page, a short confidential page,
    # a two-column page, a contract. All Arabic: the reversal and mojibake damages are
    # Arabic-specific (on the English pages of the corpus they change nothing).
    ("annual_report_2025.pdf", 2),
    ("annual_report_2025.pdf", 3),
    ("restructuring_plan_2027.pdf", 1),
    ("research_brief_two_column.pdf", 1),
    ("supply_contract_C-2026-118.pdf", 1),
]
_AR_WORD = re.compile("[ء-يً-ٰٟ]+")
_CLUSTER = re.compile("[^ً-ٰٟ][ً-ٰٟ]*")


# --------------------------------------------------------------------------- damage
def _reverse_words(text: str, share: float, rng: random.Random) -> str:
    def rev(m: re.Match[str]) -> str:
        w = m.group(0)
        if len(w) < 2 or rng.random() >= share:
            return w
        return "".join(reversed(_CLUSTER.findall(w)))

    return _AR_WORD.sub(rev, text)


def _mojibake(text: str, _rng: random.Random) -> str:
    # UTF-8 bytes read as Windows-1252: the classic "Ø§Ù„" damage.
    return codecs.decode(text.encode("utf-8"), "cp1252", errors="replace")


def _random_chars(text: str, rng: random.Random) -> str:
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789#$%&*+-=<>?@[]^_{}~|\\/" + "§¶"
    return "".join(c if c.isspace() else rng.choice(alphabet) for c in text)


def _random_arabic(text: str, rng: random.Random) -> str:
    letters = [chr(c) for c in range(0x0628, 0x063B)] + [chr(c) for c in range(0x0641, 0x064B)]
    return "".join(c if c.isspace() else rng.choice(letters) for c in text)


DAMAGES: dict[str, Callable[[str, random.Random], str]] = {
    "reversed_arabic": lambda t, r: _reverse_words(t, 1.0, r),
    "mojibake": _mojibake,
    "empty": lambda _t, _r: "",
    "random_chars": _random_chars,
    # extra probes beyond the four requested kinds
    "random_arabic_letters": _random_arabic,
    "reversed_arabic_10pct": lambda t, r: _reverse_words(t, 0.10, r),
}


def damage_blocks(blocks: list[dict[str, Any]], kind: str, seed: int) -> list[dict[str, Any]]:
    """Apply one damage to every text and table cell of a unit."""
    rng = random.Random(seed)
    fn = DAMAGES[kind]
    out = []
    for b in blocks:
        b = dict(b)
        if b.get("text"):
            b["text"] = fn(b["text"], rng)
        if b.get("rows"):
            b["rows"] = [[fn(c, rng) for c in row] for row in b["rows"]]
        out.append(b)
    return out


# --------------------------------------------------------------------------- engines
class _MemoOCR:
    """Real OCR engine, memoised per image (one OCR run per page across scenarios)."""

    def __init__(self, settings: Settings) -> None:
        self.inner = _ocr(settings)
        self.name = self.inner.name
        self.cache: dict[bytes, OCRResult] = {}

    def read(self, image: Image.Image) -> OCRResult:
        key = hashlib.sha256(image.tobytes()).digest()  # the whole image, not a prefix
        if key not in self.cache:
            self.cache[key] = self.inner.read(image)
        return self.cache[key]


class _DamagedOCR:
    """OCR that returns damaged text (scenario C)."""

    name = "damaged-ocr"

    def __init__(self, text: str) -> None:
        self.text = text

    def read(self, image: Image.Image) -> OCRResult:
        return OCRResult(self.text, self.name, 0.0)


class _Broken:
    """Stand-in for a second extractor's parse that failed."""

    @property
    def units(self) -> Any:
        raise RuntimeError("second extractor unavailable in this scenario")


# --------------------------------------------------------------------------- run
def run(corpus: Path, settings: Settings) -> dict[str, Any]:
    """Damage, process, collect."""
    truth = load_truth(corpus / "ground_truth.json")
    storage = LocalStorage(settings.storage_root)
    real_ocr = _MemoOCR(settings)
    session = sessionmaker(bind=get_engine(settings))()
    rows: list[dict[str, Any]] = []
    try:
        for fname, page in PAGES:
            v = session.scalars(
                select(DocumentVersion).where(DocumentVersion.file_name == fname)
            ).first()
            if v is None:
                raise SystemExit(f"{fname} is not ingested")
            unit = session.scalars(
                select(Unit).where(Unit.version_id == v.id, Unit.page == page)
            ).one()
            original_flags = dict(unit.quality_flags or {})
            parsed = original_flags.get(PARSED_KEY, unit.blocks)
            ref = next(
                t.text
                for path, ts in truth.items()
                if path.endswith(fname)
                for t in ts
                if t.ref.page == page
            )
            clean_q = assess(_plain(parsed))
            n_pages = session.query(Unit).filter(Unit.version_id == v.id).count()
            real_cache: dict[str, Any] = {}  # scenario A: parse the real PDF once per file
            for kind in DAMAGES:
                damaged = damage_blocks(parsed, kind, seed=page)
                damaged_text = _plain(damaged)
                for scenario in ("A", "B", "C"):
                    stage = QualityStage(
                        (lambda: real_ocr)
                        if scenario != "C"
                        else (lambda dt=damaged_text: _DamagedOCR(dt)),  # type: ignore[misc]
                        lambda: None,
                    )
                    alt_cache: dict[str, Any] = real_cache if scenario == "A" else {}
                    if scenario in ("B", "C"):
                        alt_cache["docling_other"] = _Broken()
                        alt_cache["pdfium"] = [damaged_text] * n_pages
                    flags = {k: x for k, x in original_flags.items() if k != PARSED_KEY}
                    unit.blocks, unit.quality_flags = damaged, flags
                    unit.needs_review = False
                    ctx = StageContext(session, settings, storage, v)
                    t0 = time.perf_counter()
                    stage._process(ctx, unit, "ar", alt_cache)
                    final = unit_text(unit.blocks, transcription_only=True)
                    bd = breakdown(ref, final)
                    q_damaged = (unit.quality_flags or {}).get("quality", {})
                    rows.append(
                        {
                            "page": f"{fname} p.{page}",
                            "damage": kind,
                            "scenario": scenario,
                            "clean_score": clean_q.score,
                            "damaged_score": assess(damaged_text).score
                            if damaged_text.strip()
                            else 0.0,
                            "damaged_reasons": assess(damaged_text).reasons
                            if damaged_text.strip()
                            else ["no text"],
                            "path": unit.extraction_path.value,
                            "final_score": unit.quality_score,
                            "final_reasons": q_damaged.get("reasons", []),
                            "needs_review": unit.needs_review,
                            "final_cer": scores(ref, final)["cer"] if final.strip() else 1.0,
                            # content-word recall, order-free, punctuation/orthography
                            # normalised: did the text that was kept contain the page's words?
                            "word_recall": 1 - len(bd["missing"]) / max(bd["ref_words"], 1),
                            "extra_words": bd["spurious"][:20],
                            "seconds": round(time.perf_counter() - t0, 1),
                        }
                    )
                    print(
                        f"{fname} p.{page} {kind:22s} {scenario} -> {unit.extraction_path.value}"
                        f" review={unit.needs_review} cer={rows[-1]['final_cer']:.3f}",
                        flush=True,
                    )
                    session.flush()
    finally:
        session.rollback()
        session.close()
    return {
        "generated": datetime.now(UTC).isoformat(),
        "min_score": settings.quality.min_score,
        "rows": rows,
    }


def write(rep: dict[str, Any], out_dir: Path) -> Path:
    """Markdown + JSON."""
    rows = rep["rows"]
    thr = rep["min_score"]
    L = [
        "# Quality-check damage test (Phase 2 review)",
        "",
        f"Generated {rep['generated']}. Production `QualityStage`; acceptance threshold "
        f"QUALITY_MIN_SCORE = {thr}. Scenarios: **A** real fallbacks (second extractors "
        "read the real PDF, page OCR available); **B** the text layer itself is damaged "
        "(second extractors return the same damage), so real page OCR "
        "(Nuqta-Arabic-OCR-0.8B) must recover; **C** OCR also returns damaged text, so "
        "the unit must be flagged needs_review. Final CER is against ground truth.",
        "",
        "## Damaged direct text: is it rejected?",
        "",
        "| page | damage | clean score | damaged score | rejected (< threshold) | reasons |",
        "|---|---|---:|---:|---|---|",
    ]
    seen = set()
    for r in rows:
        k = (r["page"], r["damage"])
        if k in seen:
            continue
        seen.add(k)
        L.append(
            f"| {r['page']} | {r['damage']} | {r['clean_score']:.2f} | "
            f"{r['damaged_score']:.2f} | {'yes' if r['damaged_score'] < thr else '**NO**'} |"
            f" {', '.join(r['damaged_reasons'])} |"
        )
    L += [
        "",
        "## What ingestion did",
        "",
        "| page | damage | scenario | path chosen | final score | needs_review | final CER |",
        "|---|---|---|---|---:|---|---:|",
    ]
    for r in rows:
        L.append(
            f"| {r['page']} | {r['damage']} | {r['scenario']} | {r['path']} | "
            f"{r['final_score']:.2f} | {'yes' if r['needs_review'] else 'no'} | "
            f"{r['final_cer']:.3f} |"
        )
    L += [
        "",
        "## Summary per damage",
        "",
        "| damage | rejected | A: recovered by fallback | B: recovered by OCR | C: needs_review |",
        "|---|---:|---:|---:|---:|",
    ]
    for kind in DAMAGES:
        rs = [r for r in rows if r["damage"] == kind]
        pages = {r["page"] for r in rs}

        def cnt(sc: str, pred: Callable[[dict[str, Any]], bool], rs: list[Any] = rs) -> int:
            return sum(1 for r in rs if r["scenario"] == sc and pred(r))

        rejected = sum(
            1 for p in pages if next(r for r in rs if r["page"] == p)["damaged_score"] < thr
        )
        L.append(
            f"| {kind} | {rejected}/{len(pages)} | "
            f"{cnt('A', lambda r: r['path'] in ('second', 'ocr') and r['word_recall'] >= 0.95)}"
            f"/{len(pages)} | "
            f"{cnt('B', lambda r: r['path'] == 'ocr' and r['word_recall'] >= 0.95)}"
            f"/{len(pages)} | "
            f"{cnt('C', lambda r: r['needs_review'])}/{len(pages)} |"
        )
    L.append("")
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / f"quality_damage_check_{stamp}.md"
    md.write_text("\n".join(L) + "\n", "utf-8")
    (out_dir / f"quality_damage_check_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=1), "utf-8"
    )
    return md


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    args = ap.parse_args(argv)
    print("report:", write(run(args.corpus, Settings()), REPORTS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
