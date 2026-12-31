"""Keyword vectors with light Arabic stems: an experiment that did not help (D-33-10).

With ``stems`` every Arabic word also adds its stem. The marker keeps stems and exact words
apart, so an exact match always counts more.
"""

from __future__ import annotations

from collections import Counter

from app.core.arabic import light_stem, search_tokens
from app.retrieval.sparse import B, K1, token_id


def terms(text: str, stems: bool) -> list[str]:
    tokens = search_tokens(text)
    return tokens + [f"~{light_stem(t)}" for t in tokens if "ء" <= t[0] <= "ي"] if stems else tokens


def document_vector(text: str, avg_len: float, *, stems: bool) -> tuple[list[int], list[float]]:
    """The product's BM25 term weights, with the length of the text without stems."""
    tokens = terms(text, stems)
    norm = K1 * (1 - B + B * len(search_tokens(text)) / max(avg_len, 1.0))
    merged: dict[int, float] = {}
    for tok, tf in Counter(tokens).items():
        i = token_id(tok)
        merged[i] = merged.get(i, 0.0) + tf * (K1 + 1) / (tf + norm)
    return sorted(merged), [merged[i] for i in sorted(merged)]


def query_vector(text: str, *, stems: bool) -> tuple[list[int], list[float]]:
    ids = sorted({token_id(t) for t in terms(text, stems)})
    return ids, [1.0] * len(ids)
