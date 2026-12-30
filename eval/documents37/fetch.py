"""Download the public documents of Phase 37 and build the law files.

    python -m eval.documents37.fetch        # polite and resumable; files are never committed

``sources.lock.json`` pins the SHA-256 of what was downloaded (for a law: of its text). A file
that changed at its source is reported and not used, so that results stay comparable.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).parent
FILES = ROOT / "data/eval37/files"
LOCK = HERE / "sources.lock.json"
API = "https://ar.wikisource.org/w/api.php?"


def get(url: str) -> bytes:
    for n in range(12):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 doc-benchmark"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return bytes(r.read())
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503):
                raise
            time.sleep(min(int(exc.headers.get("Retry-After") or 10), 60) + n)
    raise SystemExit("rate limited; run again later to continue")


def sources() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = yaml.safe_load((HERE / "sources.yaml").read_text("utf-8"))["files"]
    return out


def law_lines(page: str) -> list[tuple[int, str]]:
    """(heading level or 0, text) of every line of a law."""
    q = {"action": "parse", "page": page, "prop": "wikitext", "format": "json", "redirects": 1}
    wiki = json.loads(get(API + urllib.parse.urlencode(q)))["parse"]["wikitext"]["*"]
    wiki = re.sub(r"<!--.*?-->|<ref.*?(?:</ref>|/>)", "", wiki, flags=re.DOTALL)
    for _ in range(5):
        wiki = re.sub(r"\{\{[^{}]*\}\}", "", wiki)
    wiki = re.sub(r"\[\[(?:تصنيف|ملف|Category|File):[^\]]*\]\]", "", wiki)
    wiki = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", wiki)
    wiki = re.sub(r"<br\s*/?>", "\n", wiki)
    wiki = re.sub(r"<[^>]+>|'{2,}|__\w+__", "", wiki)
    out = []
    for line in wiki.splitlines():
        line = line.strip()
        h = re.fullmatch(r"(=+)\s*(.*?)\s*=+", line)
        text = h.group(2) if h else line.lstrip("*#:; ").strip()
        if text:
            out.append((len(h.group(1)) - 1 if h else 0, text))
    return out


def write_law(title: str, lines: list[tuple[int, str]], target: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement

    d = Document()
    for level, text in [(1, title), *lines]:
        p = d.add_heading(text, min(level, 4)) if level else d.add_paragraph(text)
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
        for r in p.runs:
            r._r.get_or_add_rPr().append(OxmlElement("w:rtl"))
    if target.suffix == ".docx":
        d.save(str(target))
        return
    with tempfile.TemporaryDirectory() as tmp:
        d.save(f"{tmp}/law.docx")
        subprocess.run(
            ["soffice", f"-env:UserInstallation=file://{tmp}/lo", "--headless", "--convert-to",
             "pdf", "--outdir", tmp, f"{tmp}/law.docx"],
            check=True, capture_output=True, timeout=180,
        )  # fmt: skip
        target.write_bytes(Path(tmp, "law.pdf").read_bytes())


def write_metadata() -> None:
    """Titles and roles of the files that are here, for the importer."""
    entry = [
        {"path": s["name"], "document_key": f"p37_{s['id']}", "title": s["title"],
         "roles": ["chat_user", "hr", "executive"], "order": 1}
        for s in sources() if (FILES / s["name"]).exists()
    ]  # fmt: skip
    text = json.dumps({"files": entry}, ensure_ascii=False, indent=1)
    (FILES.parent / "ingest.json").write_text(text, "utf-8")


def main() -> None:
    lock = json.loads(LOCK.read_text("utf-8")) if LOCK.exists() else {}
    FILES.mkdir(parents=True, exist_ok=True)
    for s in sources():
        target = FILES / s["name"]
        if target.exists():
            continue
        if "law" in s:
            lines = law_lines(s["law"])
            data = json.dumps(lines, ensure_ascii=False).encode()
        else:
            data = get(s["url"])
        digest = hashlib.sha256(data).hexdigest()
        if lock.setdefault(s["id"], digest) != digest:
            print(f"CHANGED at its source, not used: {s['id']}")
            continue
        if "law" in s:
            write_law(s["title"], lines, target)
        else:
            target.write_bytes(data)
        LOCK.write_text(json.dumps(lock, indent=1) + "\n", "utf-8")
        print("ok", s["id"], target.stat().st_size, flush=True)
    write_metadata()


if __name__ == "__main__":
    main()
