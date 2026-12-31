"""Read the cells of a scanned table: words with the OCR model, numbers with two readers.

A number is taken as read only when two independent readings agree, or when the shapes of its
digits leave no doubt. Otherwise the best reading is kept and the cell is marked ``unclear``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from app.ingestion.cell_image import Cell, clean_cell, faint_ink
from app.ingestion.digit_shapes import Number, read_number

#: An OCR engine: returns its text, or an ``OCRResult``.
Reader = Callable[[Image.Image], Any]

_AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_WEST = {ord(c): str(i % 10) for i, c in enumerate(_AR_DIGITS + "۰۱۲۳۴۵۶۷۸۹")}
_WEST |= {ord("٫"): ".", ord("٬"): ",", ord("،"): ","}
_NUMBER = re.compile(r"\d+(?:[.,/:٫٬-]\d+)*")
_LETTER = re.compile(r"[^\W\d_]")
_ARABIC = re.compile("[\u0621-\u064a]")
_LATIN = re.compile("[A-Za-z]")
CLEAR_LEAD, CLEAR_FIT = 0.10, 0.84  # of the digit shapes: enough without a second reading
WORD_FIT = 0.92  # shapes this good are digits, also when the model reads a word
SURE = 0.9  # the OCR model is sure of every digit


@dataclass
class Reading:
    """Text of an engine and how sure it is of each number (nothing known: empty)."""

    text: str
    numbers: dict[str, float] = field(default_factory=dict)


@dataclass
class CellText:
    """Text of a cell; ``unclear``: a number that was not confirmed, or ink without text."""

    text: str
    unclear: bool = False


def seen(result: Any) -> Reading:
    """What an engine returned."""
    if isinstance(result, str):
        return Reading(result.strip())
    return Reading(result.text.strip(), dict((result.meta or {}).get("numbers") or {}))


def numbers_in(text: str) -> list[str]:
    """Numbers as they stand in the text."""
    return _NUMBER.findall(text)


def arabic(text: str, otherwise: bool) -> bool:
    """Mostly Arabic letters? Without letters: ``otherwise``."""
    a, b = len(_ARABIC.findall(text)), len(_LATIN.findall(text))
    return a > b if a != b else otherwise


def _plain(text: str) -> str:
    return re.sub(r"\s", "", text.translate(_WEST))


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text.translate(_WEST))


def read_cells(
    crops: Sequence[Image.Image], read: Reader, check: Reader | None = None
) -> list[CellText]:
    """The cells of one table. ``check``: a second engine for Western numbers."""
    cells = [clean_cell(c) for c in crops]
    shapes = [
        {k: n for k in ("ar", "en") if (n := read_number(c.image, k))} if c else {} for c in cells
    ]
    # One table uses one kind of digits; ٥ and 0 or ١ and 1 look alike in a single cell.
    votes = 0
    for s in shapes:
        a, b = s.get("ar"), s.get("en")
        votes += (a.fit if a else 0) > (b.fit if b else 0)
        votes -= (b.fit if b else 0) > (a.fit if a else 0)
    kind = "ar" if votes > 0 else "en"
    out = []
    for crop, cell, s in zip(crops, cells, shapes, strict=True):
        if cell is None:
            faint = faint_ink(crop)  # an empty cell must not hide a number
            out.append(CellText(seen(read(crop)).text if faint else "", faint))
        elif kind == "ar":
            out.append(_eastern(crop, cell, s.get("ar"), read))
        else:
            out.append(_western(crop, cell, s.get("en"), read, check))
    return out


def _western(
    crop: Image.Image, cell: Cell, shape: Number | None, read: Reader, check: Reader | None
) -> CellText:
    other = " ".join(seen(check(cell.image)).text.split()) if check else ""
    if shape and other and not cell.beside and _plain(other) == _plain(shape.text):
        return CellText(other)  # two readings agree: the slow model is not needed
    got = seen(read(crop))
    text = " ".join(got.text.split())
    if not _digits(text):
        # Nothing was read where the others see a number, or a word: a word needs no check.
        lost = not text or (shape is not None and _digits(other) == _digits(shape.text))
        return CellText(text or other if lost else text, lost)
    if _plain(text) == _plain(other) or (shape and _plain(text) == _plain(shape.text)):
        return CellText(text)
    if _digits(text) == _digits(other) and _LETTER.search(text):
        return CellText(text)  # a label with a number: the letters are of no matter here
    if shape and other and _plain(other) == _plain(shape.text):
        return CellText(other, True)
    return CellText(text, not _sure(text, got))


def _eastern(crop: Image.Image, cell: Cell, shape: Number | None, read: Reader) -> CellText:
    got = seen(read(crop))
    text = " ".join(got.text.split())
    if shape is None:
        if not _digits(text):
            return CellText(text, not text)
        return CellText(text, not _sure(text, got))
    drawn = "".join(_AR_DIGITS[int(c)] if c.isdigit() else c for c in shape.text)
    if _plain(text) == _plain(shape.text):
        return CellText(text)
    clear = shape.lead >= CLEAR_LEAD and shape.fit >= CLEAR_FIT and not cell.beside
    word = _ARABIC.search(text) and shape.fit < WORD_FIT  # a short word can look like digits
    if word or (_LETTER.search(text) and not clear):
        return CellText(text, bool(_digits(text)) and not _sure(text, got))
    return CellText(drawn, not clear)


def _sure(text: str, got: Reading) -> bool:
    """The model is sure of the numbers of a label ("Yard 5"). A number that stands alone
    needs a second reading: the model misreads those with confidence."""
    if not _LETTER.search(text) or not got.numbers:
        return False
    return all(p >= SURE for p in got.numbers.values())


def odd_points(column: Sequence[str]) -> list[int]:
    """Numbers whose decimal point none (or nearly none) of the column shares, or the reverse.

    A speck between two digits looks like a point to every reader, so agreement proves nothing.
    """
    points = {
        i: "." in t for i, c in enumerate(column) if re.fullmatch(r"-?\d[\d.,]*%?", t := _plain(c))
    }
    for has in (True, False):
        few = [i for i, x in points.items() if x is has]
        if few and len(points) >= 4 and len(few) <= len(points) / 5:
            return few
    return []
