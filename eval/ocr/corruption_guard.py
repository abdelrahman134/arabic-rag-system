"""False and true positives of the Arabic text-layer corruption guard.

Clean text: every Arabic document of the synthetic corpus and introductions of random Arabic
Wikipedia articles (public, cached under data/cache, never committed). Damaged text: the same
texts with the three faults seen in PDF text layers.

    python -m eval.ocr.corruption_guard [--articles 300]
"""

from __future__ import annotations

import argparse
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from app.ingestion.quality import detect_corrupted_arabic

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/cache/phase33_ocr/arwiki.json"
API = "https://ar.wikipedia.org/w/api.php?"
MIN_CHARS = 200

DOTLESS = str.maketrans({"ب": "ٮ", "ف": "ڡ", "ق": "ٯ", "ن": "ں"})
PERSIAN = str.maketrans({"ي": "ی", "ك": "ک"})


def articles(n: int) -> list[str]:
    have: list[str] = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else []
    refused = 0
    while len(have) < n and refused < 5:
        q = urllib.parse.urlencode(
            {
                "action": "query", "format": "json", "generator": "random", "grnnamespace": 0,
                "grnlimit": 20, "prop": "extracts", "explaintext": 1, "exintro": 1, "exlimit": 20,
            }
        )
        req = urllib.request.Request(API + q, headers={"User-Agent": "ocr-guard-benchmark/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - fixed https host
                pages = json.load(r).get("query", {}).get("pages", {}).values()
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            refused += 1
            time.sleep(int(exc.headers.get("Retry-After") or 30) + 1)
            continue
        have += [p["extract"] for p in pages if len(p.get("extract", "")) >= MIN_CHARS]
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(have, ensure_ascii=False), encoding="utf-8")
        time.sleep(3)
    return have[:n]


def corpus() -> list[str]:
    return [
        t
        for p in sorted((ROOT / "eval/corpus").rglob("*"))
        if p.suffix in (".txt", ".md", ".csv")
        for t in [p.read_text(encoding="utf-8", errors="ignore")]
        if sum("\u0621" <= c <= "\u064a" for c in t) >= MIN_CHARS
    ]


def split_words(t: str, rng: random.Random) -> str:
    return "".join(c + (" " if "\u0621" <= c <= "\u064a" and rng.random() < 0.6 else "") for c in t)


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--articles", type=int, default=300)
    n = ap.parse_args().articles
    rng = random.Random(33)
    out: dict[str, object] = {}
    for name, texts in (("wikipedia", articles(n)), ("corpus", corpus())):
        kinds = {
            "clean (should be 0)": texts,
            "dotless letters": [t.translate(DOTLESS) for t in texts],
            "persian letters": [t.translate(PERSIAN) for t in texts],
            "split words": [split_words(t, rng) for t in texts],
        }
        for kind, group in kinds.items():
            hits = [(t, r) for t in group for ok, _, r in [detect_corrupted_arabic(t)] if ok]
            out[f"{name}: {kind}"] = {"texts": len(group), "flagged": len(hits)}
            if kind.startswith("clean"):
                for t, r in hits[:8]:
                    print("  false alarm:", r, t[:90].replace("\n", " "))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    p = ROOT / "eval/reports/phase33/corruption_guard.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
