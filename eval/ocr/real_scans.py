"""Real scans with human-checked text: proofread pages of public-domain books on Arabic Wikisource.

    python -m eval.ocr.real_scans --want 12     # polite, resumable; cached, never committed

Only pages that two readers validated or one proofread (quality 3 and 4) are used. The text is the
wiki text without markup, so small differences to the printed page (headers, notes) remain:
use the scores to compare engines and settings, not as absolute accuracy.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/cache/phase33_ocr/scans"
API = "https://ar.wikisource.org/w/api.php?"
AGENT = {"User-Agent": "ocr-benchmark/1.0"}


def get(url: str, tries: int = 4) -> bytes:
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, headers=AGENT)
            with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - https constants
                return bytes(r.read())
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            time.sleep(min(int(exc.headers.get("Retry-After") or 15), 30) + 1)
    raise SystemExit("rate limited; run again later to continue")


def api(**kw: Any) -> dict[str, Any]:
    time.sleep(2)
    out: dict[str, Any] = json.loads(get(API + urllib.parse.urlencode({"format": "json", **kw})))
    return out


def plain(wiki: str) -> str:
    t = re.sub(r"<noinclude>.*?</noinclude>", "", wiki, flags=re.DOTALL)
    t = re.sub(r"<ref.*?(</ref>|/>)", "", t, flags=re.DOTALL)
    for _ in range(4):
        t = re.sub(r"\{\{[^{}|]*\}\}", " ", t)
        t = re.sub(r"\{\{[^{}]*\|([^{}|]*)\}\}", r"\1", t)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    return re.sub(r"<[^>]+>|'{2,}|^[:;*#=]+|=+$", "", t, flags=re.MULTILINE).strip()


def pages() -> list[dict[str, Any]]:
    p = CACHE / "pages.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--want", type=int, default=12)
    ap.add_argument("--rounds", type=int, default=6)
    a = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    have = pages()
    for _ in range(a.rounds):
        if len(have) >= a.want:
            break
        found = api(
            action="query", generator="random", grnnamespace=104, grnlimit=20,
            prop="proofread|revisions|imageforpage", rvprop="content", rvslots="main",
            prppifpprop="size|fullsize",
        ).get("query", {}).get("pages", {})  # fmt: skip
        for x in found.values():
            text = plain(x.get("revisions", [{}])[0].get("slots", {}).get("main", {}).get("*", ""))
            url = (x.get("imagesforpage") or {}).get("fullsize") or ""
            book = x["title"].split("/")[0]
            if (
                x.get("proofread", {}).get("quality", 0) < 3
                or not 500 < len(text) < 4000
                or not url
                or sum(h["book"] == book for h in have) >= 2
                or len(have) >= a.want
            ):
                continue
            time.sleep(2)
            name = f"scan_{len(have):02d}.img"
            (CACHE / name).write_bytes(get("https:" + url if url.startswith("//") else url))
            have.append({"title": x["title"], "book": book, "file": name, "text": text})
            (CACHE / "pages.json").write_text(
                json.dumps(have, ensure_ascii=False, indent=1), encoding="utf-8"
            )
    for h in have:
        print(h["file"], len(h["text"]), h["title"][:90])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
