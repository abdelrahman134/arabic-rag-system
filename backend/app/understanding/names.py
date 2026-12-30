"""Stored proper names (places, ports, navies) that a question writes in Arabic.

A stored "Limassol" may be asked for as "ليماسول". Nothing here is a list of words: the words of
the question are compared with the names that the data holds, by sound (the comparison that is
used for vessels), and the multilingual embedding model must agree.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from rapidfuzz.distance import Levenshtein

from app.understanding.entities import EntityIndex, norm, sound
from app.understanding.layer import COUNTRIES

#: Columns whose values are proper names.
NAMED = ("place", "navy", "flag", "theater", "destination", "dest_port", "origin")
_WORDS = re.compile(r"[\u0621-\u064a\u0670-\u06d3]+")
#: Sound alike and also closest for the embedding model: the name is meant.
SOUND_MIN, SAME_SOUND = 0.74, 0.95
#: The embedding model must find them alike as well, and about as close as any stored name:
#: closest of all for two consonants, which are little to go by; less strict for an equal sound
#: (ميرسين is Mersin, although the model puts Marseille a little nearer).
SIMILAR_MIN = 0.45
CLOSE, CLOSE_SAME_SOUND, CLOSE_SHORT = 0.05, 0.15, 0.02


@dataclass(frozen=True)
class Spoken:
    """Words of the question that stand for a stored name."""

    words: str
    name: str
    homes: frozenset[tuple[str, str]] = field(default_factory=frozenset)  # (dataset, field)
    #: equal in sound, and not a country as well ("تونس"): the answer must respect the name.
    #: Otherwise the model only gets a hint; "الممثلة" is not Marseille.
    sure: bool = True


def _forms(phrase: str) -> list[str]:
    """The phrase, and without an attached و/ف/ب/ل/ك and the article."""
    out = [phrase]
    if len(phrase) > 4 and phrase[0] in "وفبلك":
        out.append(phrase[1:])
    return out + [f[2:] for f in out if f.startswith("ال") and len(f) > 4]


def _alike(phrase: str, name: str) -> float:
    """How alike the two sound (consonants); short names must agree completely."""
    b = "".join(sound(w) for w in norm(name).split())
    if len(b) < 2:
        return 0.0
    best = max(
        Levenshtein.normalized_similarity("".join(map(sound, f.split())), b) for f in _forms(phrase)
    )
    return best if best >= (1.0 if len(b) < 3 else SOUND_MIN) else 0.0


def _slack(alike: float, name: str) -> float:
    if len("".join(map(sound, name.split()))) < 3:
        return CLOSE_SHORT
    return CLOSE_SAME_SOUND if alike > SAME_SOUND else CLOSE


def short(name: str) -> bool:
    """Two consonants are little to go by: وصل (arrived) sounds like Salalah."""
    return len(set("".join(map(sound, norm(name).split())))) < 3


def stored(index: EntityIndex) -> dict[str, tuple[str, set[tuple[str, str]]]]:
    """Normalised name -> (as stored, columns that hold it)."""
    out: dict[str, tuple[str, set[tuple[str, str]]]] = {}
    for dataset, fields in index.values.items():
        for f in NAMED:
            for v in fields.get(f, []):
                n = norm(v)
                if len(n) >= 4 and not n.isdigit():
                    out.setdefault(n, (v, set()))[1].add((dataset, f))
    return out


def spoken_names(text: str, index: EntityIndex, embedder: Any) -> list[Spoken]:
    """Stored names behind the Arabic words of ``text`` (vessels already masked)."""
    names = {n: x for n, x in stored(index).items() if any(f != "flag" for _, f in x[1])}
    words = [w.group(0) for w in _WORDS.finditer(text)]
    phrases = [
        " ".join(words[i : i + k])
        for k in (2, 1)
        for i in range(len(words) - k + 1)
        if len("".join(words[i : i + k])) > 2
    ]
    keys = list(names)
    heard = [{j: a for j, k in enumerate(keys) if (a := _alike(p, k))} for p in phrases]
    maybe = [i for i, h in enumerate(heard) if h]
    if not maybe:  # the usual case: nothing to compare, no model call
        return []
    if index.name_vectors is None:
        index.name_vectors = _unit(embedder.embed([names[k][0].title() for k in keys]))
    sims = _unit(embedder.embed([phrases[i] for i in maybe])) @ index.name_vectors.T
    found: dict[int, tuple[float, float, str]] = {}
    for row, i in zip(sims, maybe, strict=True):
        near = [
            (a, float(row[j]), j)
            for j, a in heard[i].items()
            if row[j] >= SIMILAR_MIN and row[j] >= row.max() - _slack(a, keys[j])
        ]
        if near:
            a, s, j = max(near)
            found[i] = (a, s, keys[j])
    for i, (a, _, key) in list(found.items()):  # "في ليماسول": the one word says it as well
        if any(
            k != i and phrases[k] in phrases[i].split() and x[2] == key and x[0] >= a
            for k, x in found.items()
        ):
            del found[i]
    out: list[Spoken] = []
    order = sorted(found, key=lambda i: (-len(phrases[i].split()), -sum(found[i][:2]), i))
    for i in order:
        a, _, key = found[i]
        name, homes = names[key]
        if all(name != s.name and not set(phrases[i].split()) & set(s.words.split()) for s in out):
            sure = a > SAME_SOUND and not is_country(phrases[i])
            out.append(Spoken(phrases[i], name, frozenset(homes), sure))
    return out


def is_country(value: str) -> bool:
    v = norm(value)
    return any(v in map(norm, (code, *names)) for code, names in COUNTRIES.items())


def _unit(v: Any) -> np.ndarray[Any, Any]:
    a = np.asarray(v, dtype=np.float32)
    return np.asarray(a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-9))


__all__ = ["NAMED", "Spoken", "is_country", "spoken_names", "stored"]
