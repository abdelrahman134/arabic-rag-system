"""Is there a page measure that says when clean-up or layout reading helps? Threshold chosen on
the dev half of the real scans, checked on the held-out half.

    python -m eval.ocr.when_to_clean
"""

from __future__ import annotations

import json
from pathlib import Path

from app.ingestion.page_layout import defects
from eval import stats
from eval.ocr.benchmark import real_page

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "eval/reports/phase34/ocr"


def main() -> None:
    pages = json.loads(Path(__file__).with_name("real_pages.json").read_text("utf-8"))
    office = {i for i, p in enumerate(pages) if "المغرب" in p["title"]}  # printed laws
    runs = {}
    for v in ("before", "layout", "layout+denoise", "layout+light"):
        rows = map(json.loads, (OUT / f"tesseract__{v}.jsonl").read_text("utf-8").splitlines())
        runs[v] = {int(r["page"].split("_")[1]): r["cer"] for r in rows}
    ids = sorted(runs["before"])
    split = {i: pages[i]["split"] for i in ids}
    measure = {i: defects(real_page(i).image) for i in ids}
    out: dict[str, object] = {}
    for name, group in (("all", ids), ("printed laws", [i for i in ids if i in office]),
                        ("old books", [i for i in ids if i not in office])):  # fmt: skip
        out[name] = {"pages": len(group)} | {
            v: stats.interval([(str(i), runs[v][i]) for i in group]) for v in runs
        }
    for v in ("layout", "layout+denoise", "layout+light"):
        best = (0.0, "", 0.0, False)
        for m in ("specks", "shade", "contrast"):
            values = sorted({measure[i][m] for i in ids})
            for t in values:
                for above in (True, False):
                    use = [i for i in ids if split[i] == "dev" and (measure[i][m] > t) == above]
                    gain = sum(runs["before"][i] - runs[v][i] for i in use)
                    best = max(best, (gain, m, t, above))
        gain, m, t, above = best
        held = [i for i in ids if split[i] != "dev"]
        after = [
            (str(i), runs["before"][i] - (runs[v] if (measure[i][m] > t) == above else runs["before"])[i])
            for i in held
        ]
        out[f"{v} only when {m} {'>' if above else '<='} {t:.3g}"] = {
            "dev gain": round(gain / max(1, len(ids) - len(held)), 4),
            "held-out gain": stats._diff(after),
        }
    for k, x in out.items():
        print(k, json.dumps(x))
    (OUT / "when_to_clean.json").write_text(json.dumps(out, indent=1), "utf-8")


if __name__ == "__main__":
    main()
