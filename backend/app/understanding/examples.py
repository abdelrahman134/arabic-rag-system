"""Verified examples (development split only), retrieved by meaning with bge-m3.

Questions are embedded with their vessel names, numbers and dates masked, so the nearest
example is the one that asks for the same thing, not the one that names the same ship.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from app.understanding.meaning import Meaning

logger = logging.getLogger(__name__)
_AMOUNTS = {"gap_hours", "radius_km", "minutes"}
BANK = Path(__file__).with_name("examples.jsonl")


@dataclass(frozen=True)
class Example:
    """One question with its verified meaning."""

    question: str
    masked: str
    lang: str
    meaning: dict[str, Any]
    group: str  # wordings of the same meaning share a group
    numbers: tuple[float, ...] = ()  # numbers outside names, dates and ids


@lru_cache(maxsize=4)
def load(path: Path = BANK) -> tuple[Example, ...]:
    """The bank shipped with the application."""
    return tuple(
        Example(r["q"], r["masked"], r["lang"], r["m"], r["group"], tuple(r["numbers"]))
        for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())
    )


def clean(masked: str) -> str:
    """Text that is embedded: placeholders and punctuation normalised."""
    t = re.sub(r"[؟?.,،:!\"'()]+", " ", masked)
    return re.sub(r"\s+", " ", t).strip()


class ExampleIndex:
    """Cosine search over the bank; embeddings are computed once per process."""

    def __init__(
        self,
        embedder: Any,
        examples: tuple[Example, ...] | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self.embedder, self.cache_dir = embedder, cache_dir
        self.examples = examples if examples is not None else load()
        self._wording: dict[str, list[Example]] = {}
        for e in self.examples:
            self._wording.setdefault(clean(e.masked).lower(), []).append(e)
        self._matrix: np.ndarray[Any, Any] | None = None
        self._lock = threading.Lock()

    def _vectors(self) -> np.ndarray[Any, Any]:
        with self._lock:
            if self._matrix is None:
                self._matrix = self._load_or_embed([clean(e.masked) for e in self.examples])
            return self._matrix

    def _load_or_embed(self, texts: list[str]) -> np.ndarray[Any, Any]:
        """Bank vectors, kept on disk per model and bank content (CPU embedding takes ~20 s)."""
        path = None
        if self.cache_dir is not None:
            tag = hashlib.sha256(
                "\n".join([str(getattr(self.embedder, "name", "")), *texts]).encode()
            ).hexdigest()[:16]
            path = self.cache_dir / f"example_vectors_{tag}.npy"
            if path.exists():
                try:
                    return np.asarray(np.load(path, allow_pickle=False), dtype=np.float32)
                except (OSError, ValueError):
                    logger.warning("example vector cache unreadable, rebuilding")
        m = _unit(self.embedder.embed(texts))
        if path is not None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(f".{os.getpid()}.tmp.npy")
                np.save(tmp, m)
                tmp.replace(path)
            except OSError:  # read-only volume: keep the vectors in memory only
                logger.warning("example vector cache not written")
        return m

    def same_wording(self, masked: str, skip: str | None = None) -> Example | None:
        """The verified example with exactly this wording (all of them must agree)."""
        hits = [e for e in self._wording.get(clean(masked).lower(), []) if e.group != skip]
        return hits[0] if len({e.group for e in hits}) == 1 else None

    def nearest(
        self, masked: str, k: int = 8, skip: str | None = None
    ) -> list[tuple[float, Example]]:
        """The ``k`` most similar examples (``skip``: leave one group out, for evaluation)."""
        if not self.examples:
            return []
        sims = self._vectors() @ _unit(self.embedder.embed([clean(masked)]))[0]
        out = []
        for i in np.argsort(-sims):
            e = self.examples[int(i)]
            if skip is not None and e.group == skip:
                continue
            out.append((float(sims[i]), e))
            if len(out) == k:
                break
        return out


#: how much a fitting structure counts next to the wording (cosine similarity)
STRUCTURE = 0.06


def by_structure(
    hits: list[tuple[float, Example]], named: list[set[str]]
) -> list[tuple[float, Example]]:
    """The same hits, those first that filter on the columns the question names values of.

    ``named``: for each stored value in the question, the columns that hold it. Two values of one
    column ("Greek or Panamanian") ask for an example with two conditions on one column.
    """

    def fit(e: Example) -> float:
        theirs = [c["field"] for c in e.meaning.get("filters", []) if c["field"] not in _AMOUNTS]
        both = 0
        left = list(theirs)
        for fields in named:
            hit = next((f for f in left if f in fields), None)
            if hit:
                left.remove(hit)
                both += 1
        return both / max(len(named), len(theirs)) if named or theirs else 1.0

    return sorted(((s + STRUCTURE * fit(e), e) for s, e in hits), key=lambda x: -x[0])


def diverse(hits: list[tuple[float, Example]], n: int) -> list[Example]:
    """At most one example per meaning, nearest first."""
    seen: set[str] = set()
    out = []
    for _, e in hits:
        if e.group not in seen:
            seen.add(e.group)
            out.append(e)
        if len(out) == n:
            break
    return out


def _unit(v: Any) -> np.ndarray[Any, Any]:
    a = np.asarray(v, dtype=np.float32)
    return np.asarray(a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-9))


def meaning_of(e: Example) -> Meaning:
    return Meaning.model_validate(e.meaning)
