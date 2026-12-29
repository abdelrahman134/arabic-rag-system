"""Held-out scores of the three versions with 95 % intervals; an argument "n07,n23" leaves meanings out."""
# ruff: noqa: B023, SIM115

import json
import sys

from eval import stats
from eval.ssb.synthetic import run_eval as r
from eval.ssb.synthetic import scoring

S = "eval/reports/phase34b"
skip = set(sys.argv[1].split(",")) if len(sys.argv) > 1 else set()
t = {(x["id"], x["lang"], x["i"]): x["truth"] for x in r.items("ssb_heldout2")}
R = {}
for v in ("p33", "p34", "34b"):
    d = {}
    for l in open(f"{S}/heldout2_{v}.jsonl"):
        x = json.loads(l)
        k = (x["id"], x["lang"], x["i"])
        if x["id"] in skip:
            continue
        d[k] = float(scoring.score(t[k], x["text"], files=x["files"])["correct"])
    R[v] = d
    o = []
    for la in ("en", "ar"):
        e = {k: z for k, z in d.items() if k[1] == la}
        a, lo, hi = stats.interval((k[0], z) for k, z in e.items())
        o.append(a)
        print(
            v,
            la,
            int(sum(e.values())),
            "/",
            len(e),
            f"{a * 100:.1f} ({lo * 100:.1f}-{hi * 100:.1f})",
        )
    print("  gap", round(100 * (o[0] - o[1]), 1))
for a, b in (("p33", "p34"), ("p34", "34b"), ("p33", "34b")):
    for la in ("en", "ar"):
        f = lambda d: {k: z for k, z in d.items() if k[1] == la}
        x = stats.change(f(R[a]), f(R[b]))
        g = sum(R[b][k] > R[a][k] for k in f(R[a]))
        w = sum(R[b][k] < R[a][k] for k in f(R[a]))
        print(
            a, "->", b, la, *(f"{100 * z:+.1f}" for z in x[:3]), "better", g, "worse", w
        )
