"""Read the 30 scans the way the application reads a scanned page (no language model).

    python -m eval.docpack38.read_scans OUT.jsonl [--part 0/3] [--only t01,s02]

A scan has no stored text, so the application starts with the language it gives such a
document ("ar"); the truth's language is never passed on. Pages already in OUT are kept.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parents[1] / "backend")]


def main() -> None:
    from app.core.settings import get_settings
    from app.ingestion.model_cache import CachedOCR
    from app.ingestion.ocr import build_ocr
    from app.ingestion.parsers.pdf import render_page
    from app.ingestion.stages.quality import QualityStage
    from app.tables.extract import check_scanned, detect_tables

    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--part", default="0/1")
    p.add_argument("--only", default="")
    a = p.parse_args()
    s = get_settings()
    engine = CachedOCR(build_ocr(s), s)  # as in the application: an import finds the pages read here
    check = build_ocr(s, s.ocr.check_backend) if s.ocr.check_backend else None
    stage = QualityStage(lambda: engine, lambda: None, check)
    k, n = (int(x) for x in a.part.split("/"))
    done = {json.loads(x)["id"] for x in a.out.read_text().splitlines()} if a.out.exists() else set()
    truth = json.loads((HERE / "scan_truth.json").read_text())
    todo = [t for i, t in enumerate(truth) if i % n == k and t["id"] not in done]
    if a.only:
        todo = [t for t in truth if t["id"] in a.only.split(",") and t["id"] not in done]
    for t in todo:
        image = render_page(HERE / "scans" / t["file"], 1, s.ocr.render_dpi)
        ctx = SimpleNamespace(settings=s, stats=Counter())
        t0 = time.perf_counter()
        blocks, text, name = stage._read(ctx, image, "ar")
        doubtful = stage._doubtful_numbers(image, text)
        doubtful += [x for b in blocks for x in b.get("doubtful") or []]
        doubtful = list(dict.fromkeys(doubtful))
        for b in blocks:  # what the table stage does next
            if b.get("rows"):
                for table in detect_tables(b["rows"], header_rows_hint=b.get("header_rows") or 0)[0]:
                    good, bad, _ = check_scanned(b, table)
                    doubtful = [x for x in doubtful if x not in good - bad] + sorted(bad)
        row = {
            "id": t["id"], "seconds": round(time.perf_counter() - t0, 1), "engine": name,
            "blocks": blocks, "uncertain": list(dict.fromkeys(doubtful)),
        }
        with a.out.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(t["id"], row["seconds"], flush=True)


if __name__ == "__main__":
    main()
