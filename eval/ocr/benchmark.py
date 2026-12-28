"""OCR benchmark over the 63 synthetic pages (and optional real scans).

    python -m eval.ocr.benchmark run --engine nuqta --variant before
    python -m eval.ocr.benchmark run --engine nuqta --variant layout
    python -m eval.ocr.benchmark report

Resumable (one JSON line per page). Variants:

* ``before``  what ingestion did: 200 dpi render, whole page, shrunk to OCR_MAX_PIXELS;
* ``dpi``     300 dpi render, whole page (still shrunk by the engine);
* ``layout``  300 dpi, deskew, columns, table cells, tall blocks cut between lines (runs up to 28 Dec 2026: also pages with one block);
* ``layout+denoise`` / ``layout+light``  the same after the named clean-up.

Other models: ``--engine nuqta --model-path models/ocr/<dir> --tag nuqta-4b``.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path
from typing import Any

from PIL import Image

from eval.metrics import scores, search_form
from eval.ocr.pages import KINDS, PER_KIND, Page, make

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "eval" / "reports" / "phase34" / "ocr"
VARIANTS = ("before", "dpi", "layout", "layout+denoise", "layout+light")
_NUM = re.compile(r"\d+(?:[.,/:٫٬]\d+)*")


def pages() -> list[tuple[str, int]]:
    """Every page id, kinds interleaved so that a partial run is balanced."""
    return [(k, i) for i in range(PER_KIND) for k in KINDS]


def real_page(i: int) -> Page:
    """Scan ``i`` of ``eval.ocr.real_pages``: running head, body and footnotes."""
    from eval.ocr.real_pages import CACHE, pages, reference

    x = pages()[i]
    ref = reference(x["wiki"])
    text = "\n\n".join(ref[k] for k in ("head", "body", "notes") if ref.get(k))
    blocks = [b for b in text.split("\n\n") if b.strip()]
    with Image.open(CACHE / x["file"]) as im:
        return Page(f"real_{i}", "real", im.convert("RGB"), blocks)


def digits(text: str) -> Counter[str]:
    """Numbers as written (Arabic-Indic digits mapped to Western)."""
    return Counter(_NUM.findall(search_form(text).replace("٫", ".").replace("٬", ",")))


def digit_accuracy(truth: str, text: str) -> float:
    """Share of the page's numbers read exactly."""
    want, got = digits(truth), digits(text)
    return sum(min(n, got[x]) for x, n in want.items()) / max(1, want.total())


def cell_accuracy(rows: list[list[str]], blocks: list[dict[str, Any]]) -> float:
    """Cells read exactly (search form) and in the right row and column."""
    table = next((b["rows"] for b in blocks if b.get("rows")), [])
    hit = sum(
        search_form(cell) == search_form(table[i][j])
        for i, row in enumerate(rows)
        for j, cell in enumerate(row)
        if i < len(table) and j < len(table[i])
    )
    return hit / sum(map(len, rows))


def order_score(blocks: list[str], text: str) -> float:
    """Share of neighbouring truth blocks that appear in the right order in the output."""
    from rapidfuzz import fuzz

    out = search_form(text)
    at = []
    for b in blocks:
        key = search_form(b)[:60]
        m = fuzz.partial_ratio_alignment(key, out)
        at.append(m.dest_start if m and m.score >= 70 else None)
    pairs = list(pairwise(at))
    return sum(a is not None and b is not None and a < b for a, b in pairs) / max(1, len(pairs))


def read(
    engine: Any, image: Image.Image, variant: str, max_pixels: int, *, real: bool = False
) -> list[dict[str, Any]]:
    """Blocks of one page the way ``variant`` reads it."""
    from app.ingestion import page_layout as pl

    if variant == "before":
        # 200 dpi, then reduced to the pixel limit (real scans only reach the limit)
        k = 2 / 3 if real is False else min(1.0, (max_pixels / (image.width * image.height)) ** 0.5)
        small = image.resize((round(image.width * k), round(image.height * k)))
        return [{"kind": "paragraph", "text": engine.read(small).text}]
    if variant == "dpi":
        return [{"kind": "paragraph", "text": engine.read(image).text}]
    im, _ = pl.deskew(image)
    if variant.endswith("denoise"):
        im = pl.denoise(im)
    elif variant.endswith("light"):
        im = pl.flatten_light(im)
    return pl.read_page(im, lambda x: engine.read(x).text, max_pixels=max_pixels)


def plain(blocks: list[dict[str, Any]]) -> str:
    return "\n".join(
        b["text"] if "text" in b else "\n".join(" ".join(r) for r in b["rows"]) for b in blocks
    )


def judge(p: Page, blocks: list[dict[str, Any]]) -> dict[str, Any]:
    text = plain(blocks)
    r = scores(p.text, text) | {
        "digits": round(digit_accuracy(p.text, text), 4),
        "order": round(order_score(p.blocks, text), 4),
    }
    if p.rows:
        r["cells"] = round(cell_accuracy(p.rows, blocks), 4)
    return r


def run(a: argparse.Namespace) -> None:
    from app.core.settings import get_settings
    from app.ingestion.ocr import build_ocr

    s = get_settings()
    if a.model_path:
        s.ocr.local_path = a.model_path
    engine = build_ocr(s, a.engine)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{a.tag or a.engine}__{a.variant}.jsonl"
    done = (
        {json.loads(x)["page"] for x in path.read_text().splitlines()} if path.exists() else set()
    )
    k, n = map(int, a.shard.split("/"))
    start = time.time()
    todo = [x for x in pages() if not a.kinds or x[0] in a.kinds.split(",")]
    if a.kinds == "real":
        from eval.ocr.real_pages import pages as scans

        todo = [("real", i) for i in range(len(scans()))]
    for kind, i in todo[k::n]:
        if f"{kind}_{i}" in done or (i >= a.per_kind and kind != "real"):
            continue
        if a.max_seconds and time.time() - start > a.max_seconds:
            break
        p = real_page(i) if kind == "real" else make(kind, i)
        t0 = time.perf_counter()
        blocks = read(engine, p.image, a.variant, s.ocr.max_pixels, real=kind == "real")
        row = {"page": p.pid, "kind": kind, "s": round(time.perf_counter() - t0, 1)}
        with path.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(row | judge(p, blocks) | {"blocks": blocks}, ensure_ascii=False) + "\n"
            )


METRICS = ("cer", "wer", "digits", "order", "cells", "s")


def report() -> None:
    table: dict[str, dict[str, dict[str, float]]] = {}
    for path in sorted(OUT.glob("*__*.jsonl")):
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            if r["kind"] != "real":  # real scans are always reported on their own
                groups["all"].append(r)
            groups[r["kind"]].append(r)
        table[path.stem] = {
            g: {"n": len(rs)}
            | {m: round(sum(v) / len(v), 4) for m in METRICS if (v := [r[m] for r in rs if m in r])}
            for g, rs in groups.items()
        }
    (OUT / "summary.json").write_text(json.dumps(table, indent=1) + "\n")
    for name, groups in table.items():
        print("\n" + name)
        for g in ("all", *KINDS, "real"):
            if g in groups:
                print(f"  {g:9}", "  ".join(f"{m}={v:g}" for m, v in groups[g].items()))


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("step", choices=["run", "report"])
    ap.add_argument("--engine", default="nuqta", choices=["nuqta", "tesseract", "rapidocr"])
    ap.add_argument("--variant", default="layout", choices=VARIANTS)
    ap.add_argument("--model-path", type=Path)
    ap.add_argument("--tag", default="")
    ap.add_argument("--kinds", default="")
    ap.add_argument("--per-kind", type=int, default=PER_KIND)
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--max-seconds", type=float, default=0)
    a = ap.parse_args()
    run(a) if a.step == "run" else report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
