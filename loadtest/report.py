"""Summarise a headless Locust run (CSV) against the latency target.

    python loadtest/report.py <csv-prefix> [--target-s 30]
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path


def main() -> int:
    """Print answered / failed, p50 / p95 and PASS or FAIL."""
    ap = argparse.ArgumentParser()
    ap.add_argument("prefix")
    ap.add_argument("--target-s", type=float, default=30.0)
    args = ap.parse_args()
    with Path(f"{args.prefix}_stats.csv").open(encoding="utf-8") as fh:
        by = {r["Name"]: r for r in csv.DictReader(fh)}
    ans = by.get("chat: answer")
    if ans is None:
        print("no 'chat: answer' samples", file=sys.stderr)
        return 1
    n, fails = int(ans["Request Count"]), int(ans["Failure Count"])
    p50, p95 = float(ans["50%"]) / 1000, float(ans["95%"]) / 1000
    print(f"questions: {n} ({n - fails} answered, {fails} failed)")
    print(f"answer time p50 {p50:.1f} s, p95 {p95:.1f} s (target: p95 < {args.target_s:.0f} s)")
    if "chat: started" in by:
        q = by["chat: started"]
        print(f"queue wait p50 {float(q['50%']) / 1000:.1f} s, p95 {float(q['95%']) / 1000:.1f} s")
    ok = p95 < args.target_s and fails <= max(1, n // 100)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
