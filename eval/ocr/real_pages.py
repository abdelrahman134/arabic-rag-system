"""Phase 34 real page set: scans of public-domain Arabic books with proofread text.

    python -m eval.ocr.real_pages fetch --want 70     # polite, resumable; cached, never committed
    python -m eval.ocr.real_pages list                # writes the page list that is committed

Pages come at random from Arabic Wikisource; only pages that volunteers marked "proofread" or
"validated" are used, at most three of one book. The reference holds what is printed: running
head, body, footnotes. Half of the pages (odd positions) are held out.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/cache/phase34_ocr"
LIST = Path(__file__).with_name("real_pages.json")
API = "https://ar.wikisource.org/w/api.php?"
AGENT = {"User-Agent": "ocr-benchmark/1.0"}
PER_BOOK = 3
WIDTH = 1920


def get(url: str) -> bytes:
    """One request; waits as long as the server asks."""
    for n in range(12):
        time.sleep(3)
        try:
            req = urllib.request.Request(url, headers=AGENT)
            with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - https constants
                return bytes(r.read())
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503):
                raise
            time.sleep(min(int(exc.headers.get("Retry-After") or 10), 120) + 2 * n)
    raise SystemExit("rate limited; run again later to continue")


def scan(url: str) -> bytes:
    """The page 1920 pixels wide (about 300 dpi for a book), not the small preview."""
    url = "https:" + url if url.startswith("//") else url
    return get(re.sub(r"(page\d+-)\d+px", rf"\g<1>{WIDTH}px", url))


def _strip(t: str) -> str:
    t = re.sub(r"<!--.*?-->", "", t, flags=re.DOTALL)
    t = re.sub(r"<(math|score|timeline).*?</\1>", "", t, flags=re.DOTALL)
    for _ in range(6):
        t = re.sub(r"\{\{[^{}|]*\}\}", " ", t)
        # the text of a template is its unnamed parameters; styling ones are short codes
        t = re.sub(
            r"\{\{[^{}|]*\|([^{}]*)\}\}",
            lambda m: " ".join(
                p for p in m.group(1).split("|") if "=" not in p and re.search(r"[\u0621-\u064a\d]", p)
            ),
            t,
        )
    t = re.sub(r"\[\[(?:ملف|File|Image|صورة):[^\]]*\]\]", "", t)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"<br\s*/?>|</p>|</div>", "\n", t)
    t = re.sub(r"<[^>]+>|'{2,}|__\w+__|\{\||\|\}|^\|-.*$", "", t, flags=re.MULTILINE)
    t = re.sub(r"^[:;*#=]+|=+$", "", t, flags=re.MULTILINE)
    return re.sub(r"\n{2,}", "\n", html.unescape(t)).strip()


def reference(wiki: str) -> dict[str, str]:
    """``head``, ``body``, ``notes``: everything printed on the page."""
    outside = re.findall(r"<noinclude>(.*?)</noinclude>", wiki, flags=re.DOTALL)
    head = _strip(re.sub(r"<pagequality[^>]*>", "", outside[0])) if outside else ""
    body = re.sub(r"<noinclude>.*?</noinclude>", "", wiki, flags=re.DOTALL)
    notes = re.findall(r"<ref[^>/]*>(.*?)</ref>", body, flags=re.DOTALL)
    body = re.sub(r"<ref[^>/]*>.*?</ref>|<ref[^>]*/>", "", body, flags=re.DOTALL)
    return {"head": head, "body": _strip(body), "notes": "\n".join(map(_strip, notes))}


def pages() -> list[dict[str, Any]]:
    """The cached pages with their reference."""
    p = CACHE / "pages.jsonl"
    if not p.exists():
        return []
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
    for i, r in enumerate(rows):
        r["ref"] = reference(r["wiki"])
        r["split"] = "heldout" if i % 2 else "dev"
    return rows


def fetch(want: int) -> None:
    """Add random pages until ``want`` are cached."""
    CACHE.mkdir(parents=True, exist_ok=True)
    have = pages()
    for h in have:  # small previews of an earlier run
        with Image.open(CACHE / h["file"]) as im:
            small = im.width < WIDTH and f"-{im.width}px" in h["image"]
        if small:
            (CACHE / h["file"]).write_bytes(scan(h["image"]))
    while len(have) < want:
        q = {
            "format": "json", "action": "query", "generator": "random", "grnnamespace": 104,
            "grnlimit": 20, "prop": "proofread|revisions|imageforpage", "rvslots": "main",
            "rvprop": "content|ids", "prppifpprop": "size|fullsize",
        }  # fmt: skip
        found = json.loads(get(API + urllib.parse.urlencode(q))).get("query", {}).get("pages", {})
        for x in found.values():
            rev = x.get("revisions", [{}])[0]
            wiki = rev.get("slots", {}).get("main", {}).get("*", "")
            ref = reference(wiki)
            url = (x.get("imagesforpage") or {}).get("fullsize") or ""
            book = x["title"].split("/")[0]
            if (
                x.get("proofread", {}).get("quality", 0) < 3
                or len(ref["body"]) < 250
                or not url
                or sum(h["book"] == book for h in have) >= PER_BOOK
                or any(h["title"] == x["title"] for h in have)
                or len(have) >= want
            ):
                continue
            name = f"page_{len(have):03d}.img"
            data = scan(url)
            (CACHE / name).write_bytes(data)
            row = {
                "title": x["title"], "book": book, "revid": rev.get("revid"), "file": name,
                "quality": x["proofread"]["quality"], "image": url, "wiki": wiki,
            }  # fmt: skip
            with (CACHE / "pages.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            have = pages()
            print(len(have), x["title"], flush=True)


def main() -> int:
    """CLI."""
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("what", choices=["fetch", "list"])
    ap.add_argument("--want", type=int, default=70)
    a = ap.parse_args()
    if a.what == "fetch":
        fetch(a.want)
    keep = ("title", "revid", "quality", "split")
    rows = [{k: p[k] for k in keep} for p in pages()]
    LIST.write_text(json.dumps(rows, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print(len(rows), "pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
