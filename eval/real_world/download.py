"""Download the real-world files listed in sources.yaml and pin their hashes.

* Files go to ``eval/real_world/files/`` (gitignored); originals of sampled PDFs are kept
  in ``eval/real_world/originals/`` (also gitignored).
* ``sources.lock.json`` (committed) pins the SHA-256 and size of every original download.
  A later download whose hash differs is reported as changed upstream and is NOT used
  unless ``--update-lock`` is given, so reports stay comparable.
* PDFs with ``max_pages`` are cut to their first N pages (pypdfium2) for CPU time.

Run: ``python -m eval.real_world.download [--update-lock] [--only ID ...]``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import yaml

HERE = Path(__file__).resolve().parent
SOURCES = HERE / "sources.yaml"
LOCK = HERE / "sources.lock.json"
FILES = HERE / "files"
ORIGINALS = HERE / "originals"  # full PDFs before page sampling (gitignored)
USER_AGENT = "rag-eval-downloader/1.0 (research; public documents)"
TIMEOUT_S = 120


def load_sources() -> list[dict[str, Any]]:
    """Entries of sources.yaml."""
    data = yaml.safe_load(SOURCES.read_text("utf-8"))
    entries: list[dict[str, Any]] = data["files"]
    ids = [e["id"] for e in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate ids in sources.yaml")
    return entries


def extension(url: str) -> str:
    """File extension from the URL path (e.g. ``.pptx_.pdf`` -> ``.pdf``)."""
    name = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def fetch(url: str) -> bytes:
    """GET with a generic user agent (no personal details)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        data: bytes = resp.read()
    return data


def first_pages(src: Path, dst: Path, n: int) -> int:
    """Write the first ``n`` pages of ``src`` to ``dst``; returns the original page count."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(src))
    total = len(pdf)
    out = pdfium.PdfDocument.new()
    out.import_pages(pdf, list(range(min(n, total))))
    out.save(str(dst))
    out.close()
    pdf.close()
    return total


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--update-lock", action="store_true", help="accept changed upstream files")
    ap.add_argument("--only", nargs="*", default=None, help="ids to download")
    args = ap.parse_args(argv)

    lock: dict[str, Any] = json.loads(LOCK.read_text("utf-8")) if LOCK.exists() else {}
    ORIGINALS.mkdir(parents=True, exist_ok=True)
    FILES.mkdir(parents=True, exist_ok=True)
    problems = 0
    for e in load_sources():
        if args.only and e["id"] not in args.only:
            continue
        ext = extension(e["url"])
        sampled = ext == ".pdf" and e.get("max_pages")
        original = (ORIGINALS if sampled else FILES) / f"{e['id']}{ext}"
        try:
            data = original.read_bytes() if original.exists() else fetch(e["url"])
        except Exception as exc:  # report and continue with the other files
            print(f"FAILED   {e['id']}: {type(exc).__name__}: {exc}")
            problems += 1
            continue
        magic = {".pdf": b"%PDF", ".docx": b"PK", ".xlsx": b"PK", ".pptx": b"PK"}.get(ext)
        if magic and not data.startswith(magic):
            print(f"FAILED   {e['id']}: server returned something that is not a {ext} file")
            problems += 1
            continue
        digest = hashlib.sha256(data).hexdigest()
        pinned = lock.get(e["id"])
        if pinned and pinned["sha256"] != digest and not args.update_lock:
            print(f"CHANGED  {e['id']}: upstream file differs from sources.lock.json (not used)")
            problems += 1
            continue
        original.write_bytes(data)
        entry = {"url": e["url"], "sha256": digest, "bytes": len(data)}
        if sampled:
            pages = first_pages(original, FILES / f"{e['id']}{ext}", int(e["max_pages"]))
            entry |= {"pages_total": pages, "pages_used": min(pages, int(e["max_pages"]))}
        lock[e["id"]] = entry
        print(f"ok       {e['id']}{ext}  {len(data) / 1e6:.2f} MB  sha256 {digest[:12]}")
    LOCK.write_text(json.dumps(lock, indent=1, sort_keys=True) + "\n", "utf-8")
    print(f"lock: {LOCK} ({len(lock)} entries); problems: {problems}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
