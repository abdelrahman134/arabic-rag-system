"""Value index: every stored text value, how it is said, and the table and column that hold it.

Built from the data (what is stored where) and ``values.yaml`` (how it is said in English and
Arabic). Words of a question are linked to values *before* the model reads the question. A link
says that the words name a stored value; it does not say what the question wants with it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.understanding.entities import norm
from app.understanding.layer import COUNTRIES, DATASETS

#: group of ``values.yaml`` -> columns that hold such values
COLUMNS = {
    "flag": ("flag",),
    "severity": ("severity",),
    "kind": ("kind",),
    "class": ("class",),
    "confidence": ("confidence",),
    "type": ("ship_type", "vessel_type"),
    "navy": ("navy",),
    "place": ("place", "destination", "dest_port", "origin"),
}
#: Columns whose stored spelling is a name of its own. The others ("high", "global") hold words
#: that a question can use for something else: only a hint.
NAMES = {"flag", "severity", "class", "ship_type", "vessel_type", "navy", "place",
         "destination", "dest_port", "origin"}  # fmt: skip
HINTS = {"confidence", "theater", "kind", "status"}
_ARABIC = re.compile(r"[\u0621-\u064a]")
_LONGEST = 6

Home = tuple[str, str, str]  # (dataset, field, stored value)


@dataclass(frozen=True)
class Link:
    """Words of the question that name a stored value."""

    words: str  # as written
    start: int  # position of the first word
    end: int
    label: str  # reader-facing name of the value
    group: str
    homes: frozenset[Home]  # empty: a known value that no table holds
    sure: bool  # False: the words also have other meanings

    def says(self, field: str, value: str) -> bool:
        """The condition ``field = value`` is this value."""
        v = norm(value)
        return any(f == field and norm(s) == v for _, f, s in self.homes) or v == norm(self.label)

    @property
    def fields(self) -> set[str]:
        return {f for _, f, _ in self.homes}

    @property
    def datasets(self) -> set[str]:
        return {d for d, _, _ in self.homes}


#: "حدثًا حرجًا": the alef only carries the ending of "حدث حرج"
_TANWEEN = re.compile("(?:\u064b\u0627|\u0627\u064b)(?!\\w)")


def words_of(text: str) -> list[str]:
    """The words of a question, as :func:`norm` splits them."""
    return norm(_TANWEEN.sub("", text)).split()


def core(word: str) -> str:
    """A word without article, plural and gender endings; the same for forms and questions."""
    w = word.replace("ة", "ه").replace("ى", "ي")
    if not _ARABIC.search(w):
        return w[:-1] if len(w) > 4 and w.endswith("S") and not w.endswith("SS") else w
    if w.startswith("ال") and len(w) > 4:
        w = w[2:]
    for end, left in (("يين", 4), ("ين", 4), ("ون", 4), ("ات", 4), ("ه", 3)):
        if w.endswith(end) and len(w) - len(end) >= left:
            return w[: -len(end)] + ("ي" if end == "يين" else "")
    return w


def _heads(word: str) -> list[str]:
    """The first word of a phrase with and without an attached و ف ب ل ك."""
    out = [word]
    if _ARABIC.search(word):
        w = word
        if w[0] in "وف" and len(w) > 3:
            w = w[1:]
            out.append(w)
        if w.startswith("لل") and len(w) > 4:
            out += ["ال" + w[2:], w[2:]]
        elif w[0] in "بلك" and len(w) > 3:  # لمصر
            out.append(w[1:])
    return [core(x) for x in out]


@lru_cache(maxsize=1)
def _said() -> dict[str, dict[str, tuple[list[str], list[str]]]]:
    raw = yaml.safe_load((Path(__file__).with_name("values.yaml")).read_text(encoding="utf-8"))
    return {
        g: {str(v): ([str(x) for x in f[0]], [str(x) for x in f[1]]) for v, f in vs.items()}
        for g, vs in raw.items()
    }


def _label(group: str, value: str) -> str:
    return COUNTRIES[value][0] if group == "flag" and value in COUNTRIES else value


class ValueIndex:
    """Forms of all stored values. ``stored``: dataset -> field -> values."""

    def __init__(self, stored: Mapping[str, Mapping[str, Iterable[str]]]) -> None:
        self.forms: dict[tuple[str, ...], list[tuple[str, str, frozenset[Home], bool]]] = {}
        held: dict[str, dict[str, set[Home]]] = {}  # field -> normalised value -> homes
        for d, fields in stored.items():
            for f, values in fields.items():
                for v in values:
                    held.setdefault(f, {}).setdefault(norm(str(v)), set()).add((d, f, str(v)))
        linked: set[Home] = set()
        for group, columns in COLUMNS.items():
            for value, (en, ar) in _said().get(group, {}).items():
                names = [value]
                if group == "flag" and value in COUNTRIES:
                    names = [value, *COUNTRIES[value]]
                homes = {
                    h
                    for f in columns
                    for n in names
                    for h in held.get(f, {}).get(norm(n), ())
                    if group != "kind" or h[0] == "events"
                }
                linked |= homes
                own = names[1:] if group == "flag" else []
                if group in ("type", "navy", "place"):
                    own = [] if f"?{value.lower()}" in en else [value]  # reviewed as weak
                for form in [*own, *en, *ar]:
                    self._add(form, _label(group, value), group, homes)
        for column, (en, ar) in _said().get("yes_no", {}).items():
            homes = {(d, column, "1") for d, t in DATASETS.items() if column in t.fields}
            for form in [*en, *ar]:
                self._add(form, column, "yes_no", homes)
        for f in sorted(NAMES | HINTS):
            for homes in held.get(f, {}).values():
                v = sorted(homes)[0][2]
                if not homes <= linked and len(norm(v)) > 3 and not norm(v).isdigit():
                    self._add(v if f in NAMES else f"?{v}", v, f, homes)

    def _add(self, form: str, label: str, group: str, homes: set[Home]) -> None:
        sure = not form.startswith("?")
        key = tuple(core(w) for w in words_of(form.lstrip("?")))
        if key and len(key) <= _LONGEST:
            entry = (label, group, frozenset(homes), sure)
            here = self.forms.setdefault(key, [])
            if entry not in here:
                here.append(entry)

    def link(self, text: str, skip: Iterable[int] = ()) -> list[Link]:
        """Values named in ``text``, longest wording first, in question order. ``skip``: words
        (positions) that belong to something else, such as the name of a vessel."""
        words = words_of(text)
        plain = [core(w) for w in words]
        out: list[Link] = []
        taken: set[int] = set(skip)
        for n in range(min(_LONGEST, len(words)), 0, -1):
            for i in range(len(words) - n + 1):
                span = range(i, i + n)
                if taken & set(span):
                    continue
                hits = next(
                    (
                        h
                        for head in _heads(words[i])
                        if (h := self.forms.get((head, *plain[i + 1 : i + n])))
                    ),
                    None,
                )
                if not hits:
                    continue
                taken |= set(span)
                # one wording, several columns ("Singapore": a flag and a port)
                homes = frozenset(x for h in hits for x in h[2])
                best = next((h for h in hits if h[2]), hits[0])
                out.append(
                    Link(
                        " ".join(words[i : i + n]),
                        i,
                        i + n,
                        best[0],
                        best[1],
                        homes,
                        any(h[3] for h in hits),
                    )
                )
        out += self._shared(words, plain, out, taken)
        return sorted(out, key=lambda x: x.start)

    def _shared(
        self, words: list[str], plain: list[str], links: list[Link], taken: set[int]
    ) -> list[Link]:
        """ "medium and high confidence": the second value shares a word with its neighbour."""
        out: list[Link] = []
        for x in [x for x in links if x.sure and x.homes and x.end - x.start == 2]:
            first, last = plain[x.start], plain[x.end - 1]
            for i in (x.end, x.end + 1, x.start - 1, x.start - 2):
                if i in taken or not 0 <= i < len(words):
                    continue
                keys = [k for w in _heads(words[i]) for k in ((first, w), (w, last))]
                hits = [h for k in keys for h in self.forms.get(k, ()) if h[3] and h[1] == x.group]
                other = next((h for h in hits if h[0] != x.label and h[2]), None)
                if other:
                    taken.add(i)
                    out.append(Link(words[i], i, i + 1, other[0], x.group, other[2], True))
        return out


def find(phrase: str, words: list[str]) -> set[int]:
    """Positions of a quoted phrase in the words of the question; empty when it is not there.

    Endings and attached particles may differ, and words between the quoted ones may be left out,
    but every quoted word must be in the question.
    """
    said = [core(w) for w in words_of(phrase)]
    if not said:
        return set()
    here = [set(_heads(w)) | {core(w)} for w in words]
    for i in range(len(words) - len(said) + 1):
        if all(said[k] in here[i + k] or said[k] in _heads(words[i + k]) for k in range(len(said))):
            return set(range(i, i + len(said)))
    out: set[int] = set()
    for w in said:
        at = next((i for i, h in enumerate(here) if w in h and i not in out), None)
        if at is None:
            return set()
        out.add(at)
    return out


__all__ = ["Link", "ValueIndex", "core", "find", "words_of"]
