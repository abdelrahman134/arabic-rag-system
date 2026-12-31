"""Find which stored vessels a question names.

Order: identifier -> exact normalised name (longest first) -> typo-tolerant name -> Arabic
spelling of a Latin name (or the reverse) compared by sound. A name is never proof of
identity: when several stored identities fit, all are returned and the caller asks.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from app.understanding.slots import Slots, numbers_in

FUZZY_MIN = 84.0
SOUND_MIN = 0.74
_TOKEN = re.compile(r"[A-Za-z]+(?:[\-'.][A-Za-z]+)*|\d+|[\u0621-\u064a\u0670-\u06d3]+")
_AR = re.compile(r"[\u0621-\u064a]")


@dataclass(frozen=True)
class Identity:
    """One stored vessel identity in one or more tables."""

    name: str | None
    mmsi: str | None
    imo: str | None = None
    datasets: frozenset[str] = frozenset()

    @property
    def label(self) -> str:
        return self.name or (f"MMSI {self.mmsi}" if self.mmsi else "?")


@dataclass
class Mention:
    """A piece of the question that names a vessel."""

    text: str
    how: str  # id | exact | fuzzy | sound | unknown
    matches: list[Identity]
    score: float = 100.0
    span: tuple[int, int] = (0, 0)  # token positions


@dataclass
class Linked:
    """Result of linking one question."""

    mentions: list[Mention] = field(default_factory=list)
    #: ordinary words that sound like a stored name ("كانت"): a ship only if the model says so
    maybe: list[Mention] = field(default_factory=list)
    masked: str = ""
    #: numbers that are not part of a vessel name, date or identifier
    numbers: list[float] = field(default_factory=list)


def norm(name: str) -> str:
    """Upper case, no accents/punctuation, single spaces."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", s).strip().upper()


_SOUND_AR = {
    "ب": "b",
    "ت": "t",
    "ث": "s",
    "ج": "g",
    "ح": "h",
    "خ": "k",
    "د": "d",
    "ذ": "z",
    "ر": "r",
    "ز": "z",
    "س": "s",
    "ش": "x",
    "ص": "s",
    "ض": "d",
    "ط": "t",
    "ظ": "z",
    "ع": "",
    "غ": "g",
    "ف": "f",
    "ق": "k",
    "ك": "k",
    "ل": "l",
    "م": "m",
    "ن": "n",
    "ه": "h",
    "ة": "",
    "و": "",
    "ي": "",
    "ى": "",
    "ا": "",
    "أ": "",
    "إ": "",
    "آ": "",
    "ؤ": "",
    "ئ": "",
    "ء": "",
    "پ": "b",
    "چ": "x",
    "ڤ": "f",
    "گ": "g",
}


def sound(word: str) -> str:
    """Consonant skeleton shared by an Arabic spelling and its Latin form."""
    if _AR.search(word):
        s = "".join(_SOUND_AR.get(c, "") for c in word)
    else:
        w = word.lower()
        for a, b in (
            ("sch", "x"),
            ("tch", "x"),
            ("sh", "x"),
            ("ch", "x"),
            ("kh", "k"),
            ("gh", "g"),
            ("ph", "f"),
            ("th", "t"),
            ("dh", "z"),
            ("ck", "k"),
            ("qu", "k"),
            ("x", "ks") if "x" in w and "sh" not in w and "ch" not in w else ("\0", ""),
        ):
            w = w.replace(a, b)
        w = re.sub(r"c(?=[eiy])", "s", w).replace("c", "k").replace("q", "k")
        w = w.replace("p", "b").replace("v", "f").replace("j", "g")
        s = re.sub(r"[aeiouyw\W\d_]", "", w)
        if s.endswith("h") and word.lower().endswith("h"):
            s = s[:-1]
    return re.sub(r"(.)\1+", r"\1", s)


_FULL_AR = _SOUND_AR | {
    "و": "o",
    "ي": "i",
    "ى": "a",
    "ا": "a",
    "أ": "a",
    "إ": "i",
    "آ": "a",
    "ة": "a",
    "ع": "a",
}


def spelled(word: str) -> str:
    """Rough Latin reading including long vowels (tie-breaker for :func:`sound`)."""
    if _AR.search(word):
        return "".join(_FULL_AR.get(c, "") for c in word)
    w = word.lower().replace("ou", "o").replace("oo", "o").replace("ee", "i").replace("ea", "i")
    return (
        w.replace("p", "b").replace("v", "f").replace("c", "k").replace("u", "o").replace("e", "i")
    )


def _folded(word: str) -> str:
    """One spelling for the forms of alef, ya and ta marbuta; no vowel marks."""
    word = re.sub("[\u064b-\u0652\u0640]", "", word)
    return word.translate(str.maketrans("أإآىةؤئ", "ااايهوي"))


@cache
def _common() -> frozenset[str]:
    text = Path(__file__).with_name("common_ar.txt").read_text(encoding="utf-8")
    return frozenset(map(_folded, text.split()))


def ordinary(text: str) -> bool:
    """Every Arabic word of the text is a common word of the language, not only a name."""
    words = [_folded(w) for w in text.split() if _AR.search(w)]
    return bool(words) and all(
        len(w) == 1 or any(f[0] in _common() for f in _strip_prefix([w])) for w in words
    )


def _roman(tok: str) -> str:
    """II / 2 written either way."""
    return {"II": "2", "III": "3", "IV": "4", "VI": "6", "VII": "7", "VIII": "8"}.get(tok, tok)


class EntityIndex:
    """Names and identifiers of the tables this caller may read."""

    def __init__(self, identities: list[Identity]) -> None:
        self.identities = identities
        #: dataset -> field -> stored values (set by the store)
        self.values: dict[str, dict[str, list[str]]] = {}
        #: newest time in the data, which is "now" for every question (set by the store)
        self.until: datetime | None = None
        #: embeddings of the stored proper names (names.py), computed on first use
        self.name_vectors: Any = None
        #: forms of the stored values (values.py), built on first use
        self.value_index: Any = None
        self.by_id: dict[str, list[Identity]] = {}
        self.by_name: dict[str, list[Identity]] = {}
        for i in identities:
            for v in (i.mmsi, i.imo):
                if v:
                    self.by_id.setdefault(v, []).append(i)
            if i.name and norm(i.name):
                self.by_name.setdefault(norm(i.name), []).append(i)
        self._words = {n: n.split() for n in self.by_name}
        self._max = max((len(w) for w in self._words.values()), default=0)
        self._sound = {
            n: [w if w.isdigit() else sound(w) for w in map(_roman, ws)]
            for n, ws in self._words.items()
        }

    def name_matches(self, text: str) -> list[Identity]:
        """Identities for a name given on its own (as copied by the parser)."""
        got = self._best(text.split(), alone=True)
        return got[1] if got else []

    # ------------------------------------------------------------------ linking
    def link(self, slots: Slots) -> Linked:
        """All vessel mentions of a question and the question with them masked."""
        out = Linked()
        for v in [*slots.mmsi, *slots.imo]:
            hits = _unique(self.by_id.get(v, []))
            out.mentions.append(Mention(v, "id" if hits else "unknown", hits))
        for v in slots.invalid_ids:
            hits = _unique(self.by_id.get(v, []))
            out.mentions.append(Mention(v, "id" if hits else "unknown", hits))
        toks = [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(slots.residual)]
        used = [t[0] in ("VESSEL", "DATE", "RECORD") for t in toks]
        spans: list[tuple[int, int]] = []
        for how in ("exact", "fuzzy", "sound"):
            found: list[tuple[float, int, int, list[Identity]]] = []
            for size in range(min(self._max + 1, len(toks)), 0, -1):
                for i in range(len(toks) - size + 1):
                    if any(used[i : i + size]):
                        continue
                    got = self._match([t[0] for t in toks[i : i + size]], how)
                    if got is not None:
                        found.append((got[0], size, i, got[1]))
            # Best reading first (for equal scores the longer one), so a neighbouring word
            # never gets absorbed into a name that already matches without it.
            for score, size, i, hits in sorted(found, key=lambda x: (-x[0], -x[1], x[2])):
                if any(used[i : i + size]):
                    continue
                words = " ".join(t[0] for t in toks[i : i + size])
                words = words.removesuffix("'s").removesuffix("\u2019s")
                if how == "sound" and ordinary(words):
                    out.maybe.append(Mention(words, how, hits, score, (i, i + size)))
                    continue
                out.mentions.append(Mention(words, how, hits, score, (i, i + size)))
                used[i : i + size] = [True] * size
                spans.append((toks[i][1], toks[i + size - 1][2]))
        out.mentions.sort(key=lambda m: m.span)
        text = slots.residual
        for a, b in sorted(spans, reverse=True):
            text = f"{text[:a]}VESSEL{text[b:]}"
        out.numbers = numbers_in(text)
        text = re.sub(r"(?<![\w.])\d+(?:[.,]\d+)*(?!\w)", "NUM", text)
        out.masked = re.sub(r"\s+", " ", text).strip()
        return out

    def _best(self, words: list[str], alone: bool = False) -> tuple[float, list[Identity]] | None:
        for how in ("exact", "fuzzy", "sound"):
            got = self._match(words, how)
            if got:
                return got
        return None

    def _match(self, words: list[str], how: str) -> tuple[float, list[Identity]] | None:
        arabic = any(_AR.search(w) for w in words)
        if how == "exact":
            hits = self.by_name.get(norm(" ".join(words)))
            return (100.0, _unique(hits)) if hits else None
        if how == "fuzzy":
            if arabic:
                return None
            q = norm(" ".join(words))
            if len(q.replace(" ", "")) < 5:
                return None
            scored = [
                (fuzz.ratio(q, n), n)
                for n in self.by_name
                if _digits(q) == _digits(n) and q[:1] == n[:1] and fuzz.ratio(q, n) >= FUZZY_MIN
            ]
            return self._top(scored, margin=4.0)
        if not arabic:
            return None
        best: list[tuple[float, str]] = []
        for form in _strip_prefix(words):
            snd = [w if w.isdigit() else sound(w) for w in form]
            whole = "".join(map(spelled, form))
            for n, target in self._sound.items():
                if abs(len(target) - len(snd)) > 1:
                    continue  # one word more or less: compared joined
                if [x for x in snd if x.isdigit()] != [x for x in target if x.isdigit()]:
                    continue
                a, b = "".join(snd), "".join(target)
                letters = len(re.sub(r"\d", "", b))
                if letters < 2 or not a:
                    continue
                sim = Levenshtein.normalized_similarity(a, b)
                if sim < (1.0 if letters < 4 else 0.81 if letters < 6 else SOUND_MIN):
                    continue
                full = fuzz.ratio(whole, "".join(map(spelled, self._words[n]))) / 100
                score = 0.6 * sim + 0.4 * full
                if score >= (0.8 if letters < 4 else SOUND_MIN):
                    best.append((100 * score, n))
        return self._top(best, margin=6.0)

    def _top(
        self, scored: list[tuple[float, str]], margin: float
    ) -> tuple[float, list[Identity]] | None:
        if not scored:
            return None
        scored.sort(key=lambda x: (-x[0], x[1]))
        top = scored[0][0]
        close = list(dict.fromkeys(n for s, n in scored if s >= top - margin))
        # Two names that differ only in a number/numeral are different ships, never "close".
        if len(close) > 1 and top >= 97:
            close = [scored[0][1]]
        return top, _unique([i for n in close for i in self.by_name[n]])


def _digits(s: str) -> list[str]:
    return [_roman(t) for t in s.split() if t.isdigit() or _roman(t) != t]


def _strip_prefix(words: list[str]) -> list[list[str]]:
    """The words, and the words without an attached و/ل/ب/ك/ف on the first one."""
    forms = [words]
    if words and len(words[0]) > 3 and words[0][0] in "ولبكف":
        forms.append([words[0][1:], *words[1:]])
    return forms


def _unique(items: list[Identity]) -> list[Identity]:
    """One entry per real identity (same MMSI in several tables = one vessel)."""
    out: dict[str, Identity] = {}
    for i in items:
        key = i.mmsi or i.imo or f"name:{i.name}"
        if key in out:
            o = out[key]
            out[key] = Identity(
                o.name or i.name, o.mmsi or i.mmsi, o.imo or i.imo, o.datasets | i.datasets
            )
        else:
            out[key] = i
    return list(out.values())
