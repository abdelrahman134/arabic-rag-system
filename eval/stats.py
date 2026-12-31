"""95 % confidence intervals for shares of questions.

Wordings of one meaning succeed or fail together, so they are not independent: intervals are
resampled over meanings (cluster bootstrap), which is wider and honest. A change is judged on
the same questions before and after.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Iterable

ROUNDS = 4000


def interval(rows: Iterable[tuple[str, float]], seed: int = 34) -> tuple[float, float, float]:
    """(share, low, high) of (cluster, value) pairs."""
    groups: dict[str, list[float]] = defaultdict(list)
    for key, v in rows:
        groups[key].append(float(v))
    g = [(sum(v), len(v)) for v in groups.values()]
    if not g:
        return (0.0, 0.0, 0.0)
    total = sum(a for a, _ in g) / sum(b for _, b in g)
    if total in (0.0, 1.0):  # the bootstrap has no spread here: rule of three on clusters
        edge = min(1.0, 3 / len(g))
        return (total, total - edge if total else 0.0, 1.0 if total else edge)
    rnd = random.Random(seed)
    means = []
    for _ in range(ROUNDS):
        pick = rnd.choices(g, k=len(g))
        means.append(sum(a for a, _ in pick) / sum(b for _, b in pick))
    means.sort()
    return (total, means[int(0.025 * ROUNDS)], means[int(0.975 * ROUNDS) - 1])


def change(
    before: dict[tuple[str, ...], float], after: dict[tuple[str, ...], float]
) -> tuple[float, float, float, int]:
    """(difference, low, high, questions) on the questions both runs answered; key[0] = meaning."""
    keys = sorted(set(before) & set(after))
    d, lo, hi = _diff([(k[0], after[k] - before[k]) for k in keys])
    return d, lo, hi, len(keys)


def _diff(rows: list[tuple[str, float]], seed: int = 34) -> tuple[float, float, float]:
    groups: dict[str, list[float]] = defaultdict(list)
    for key, v in rows:
        groups[key].append(v)
    g = [(sum(v), len(v)) for v in groups.values()]
    if not g:
        return (0.0, 0.0, 0.0)
    rnd = random.Random(seed)
    means = sorted(
        sum(a for a, _ in p) / sum(b for _, b in p)
        for p in (rnd.choices(g, k=len(g)) for _ in range(ROUNDS))
    )
    return (
        sum(a for a, _ in g) / sum(b for _, b in g),
        means[int(0.025 * ROUNDS)],
        means[int(0.975 * ROUNDS) - 1],
    )
