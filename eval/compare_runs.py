"""Before/after on the same questions: python -m eval.compare_runs before.jsonl after.jsonl split."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from eval.ssb.synthetic import scoring
from eval.ssb.synthetic.meaning_match import same_meaning
from eval.ssb.synthetic.run_eval import items
from eval.stats import change


def main() -> None:
    """Print the change per language, and the questions that flipped."""
    todo = {(x["id"], x["lang"], str(x["i"])): x for x in items(sys.argv[3])}
    runs = []
    for p in sys.argv[1:3]:
        got = {}
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            k = (r["id"], r["lang"], str(r["i"]))
            if k in todo:
                ok = scoring.score(todo[k]["truth"], r["text"], files=r["files"])["correct"]
                got[k] = (float(ok), float(same_meaning(todo[k]["m"], r.get("meaning") or {})), r)
        runs.append(got)
    for lang in ("en", "ar"):
        for name, i in (("answer correct", 0), ("meaning correct", 1)):
            a, b = ({k: v[i] for k, v in run.items() if k[1] == lang} for run in runs)
            d, lo, hi, n = change(a, b)
            both = sorted(set(a) & set(b))
            print(
                f"{lang} {name}: {sum(a[k] for k in both):.0f} -> {sum(b[k] for k in both):.0f} "
                f"of {n}; {100 * d:+.1f} points (95% {100 * lo:+.1f} to {100 * hi:+.1f})"
            )
    for k in sorted(set(runs[0]) & set(runs[1])):
        a, b = runs[0][k], runs[1][k]
        if a[0] != b[0]:
            print("fixed " if b[0] else "BROKEN", *k, todo[k]["q"][:90])


if __name__ == "__main__":
    main()
