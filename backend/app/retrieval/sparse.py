"""BM25 sparse vectors over §6-normalised tokens (CLAUDE.md §6, §7.5).

The document side stores BM25 term-frequency weights; Qdrant applies IDF at query time
(``Modifier.IDF``), so the index needs no global statistics. Queries use weight 1 per
distinct term. Token ids are a stable 32-bit hash of the normalised token.
"""

from __future__ import annotations

import zlib
from collections import Counter

from app.core.arabic import light_stem, search_tokens

K1 = 1.2
B = 0.75


def token_id(token: str) -> int:
    """Stable 32-bit id of a normalised token."""
    return zlib.crc32(token.encode("utf-8"))


def _terms(text: str, stems: bool) -> list[str]:
    """Search tokens; with ``stems`` every Arabic token also adds its light stem.

    The marker keeps stems and exact words apart, so an exact match always counts more.
    """
    tokens = search_tokens(text)
    return tokens + [f"~{light_stem(t)}" for t in tokens if "ء" <= t[0] <= "ي"] if stems else tokens


def document_vector(
    text: str, avg_len: float, *, stems: bool = False
) -> tuple[list[int], list[float]]:
    """BM25 TF part per term: tf*(k1+1) / (tf + k1*(1-b+b*len/avg_len))."""
    tokens = _terms(text, stems)
    if not tokens:
        return [], []
    counts = Counter(tokens)
    length = len(search_tokens(text)) if stems else len(tokens)
    norm = K1 * (1 - B + B * length / max(avg_len, 1.0))
    merged: dict[int, float] = {}
    for tok, tf in counts.items():
        idx = token_id(tok)
        merged[idx] = merged.get(idx, 0.0) + tf * (K1 + 1) / (tf + norm)
    idxs = sorted(merged)
    return idxs, [merged[i] for i in idxs]


def query_vector(text: str, *, stems: bool = False) -> tuple[list[int], list[float]]:
    """Each distinct normalised query term with weight 1 (IDF comes from Qdrant)."""
    idxs = sorted({token_id(t) for t in _terms(text, stems)})
    return idxs, [1.0] * len(idxs)
