"""BM25 sparse vectors over §6-normalised tokens (CLAUDE.md §6, §7.5).

The document side stores BM25 term-frequency weights; Qdrant applies IDF at query time
(``Modifier.IDF``), so the index needs no global statistics. Queries use weight 1 per
distinct term. Token ids are a stable 32-bit hash of the normalised token.
"""

from __future__ import annotations

import zlib
from collections import Counter

from app.core.arabic import search_tokens

K1 = 1.2
B = 0.75


def token_id(token: str) -> int:
    """Stable 32-bit id of a normalised token."""
    return zlib.crc32(token.encode("utf-8"))


def document_vector(text: str, avg_len: float) -> tuple[list[int], list[float]]:
    """BM25 TF part per term: tf*(k1+1) / (tf + k1*(1-b+b*len/avg_len))."""
    tokens = search_tokens(text)
    if not tokens:
        return [], []
    counts = Counter(tokens)
    norm = K1 * (1 - B + B * len(tokens) / max(avg_len, 1.0))
    merged: dict[int, float] = {}
    for tok, tf in counts.items():
        idx = token_id(tok)
        merged[idx] = merged.get(idx, 0.0) + tf * (K1 + 1) / (tf + norm)
    idxs = sorted(merged)
    return idxs, [merged[i] for i in idxs]


def query_vector(text: str) -> tuple[list[int], list[float]]:
    """Each distinct normalised query term with weight 1 (IDF comes from Qdrant)."""
    idxs = sorted({token_id(t) for t in search_tokens(text)})
    return idxs, [1.0] * len(idxs)
