"""Stratified sampling: a limited run covers every category in both languages.

Taking the first N rows of the question bank tested one category out of 23.
"""

from __future__ import annotations

import random
from typing import Any


def stratified(
    items: list[dict[str, Any]], limit: int, seed: int = 33, language: str = "language"
) -> list[dict[str, Any]]:
    """Up to ``limit`` items, one per (category, language) in turn, in a repeatable order."""
    rng = random.Random(seed)
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for it in items:
        buckets.setdefault((str(it.get("category")), str(it.get(language))), []).append(it)
    for rows in buckets.values():
        rng.shuffle(rows)
    out: list[dict[str, Any]] = []
    while len(out) < limit and any(buckets.values()):
        for key in sorted(buckets):
            if buckets[key] and len(out) < limit:
                out.append(buckets[key].pop())
    return out
