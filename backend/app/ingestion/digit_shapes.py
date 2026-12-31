"""Read printed numbers by the shape of their digits (no model).

The OCR model misreads Arabic digits that stand alone in a table cell (٢ and ٣, ٧ and ٨, a
decimal point and ٠), and Tesseract cannot read them at all. In print the digits do not touch,
so every mark of ink is one digit or separator. It is compared with the digits of free fonts
(``digit_shapes.npz``, made by ``scripts/make_digit_shapes.py``).

Not for handwriting, and not for words: ``None`` when a mark looks like no digit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage

HEIGHT, WIDTH = 24, 20
SMALL = 0.45  # of the height of the digits: dots, commas and the Arabic zero
SCALE = 500  # of the stored shapes
INK = (0.35, 0.5, 0.65)
DISAGREE = 0.05  # the most lead when the limits differ, or when a mark may be dust
LIKE = 0.80  # below this a mark is no digit
Array = np.ndarray[Any, Any]


@dataclass
class Number:
    """A number read by shape."""

    text: str
    #: how well the least certain digit fits, and how far the next digit is behind (0..1)
    fit: float
    lead: float


def glyph(ink: Array) -> Array:
    """A mark (0..1, 1 = ink) at a fixed size, its proportions kept, as a unit vector."""
    h, w = ink.shape
    k = min(HEIGHT / h, WIDTH / w)
    size = (max(1, round(w * k)), max(1, round(h * k)))
    im = Image.fromarray((np.clip(ink, 0, 1) * 255).astype(np.uint8)).resize(
        size, Image.Resampling.BOX if k < 1 else Image.Resampling.BICUBIC
    )
    page = np.zeros((HEIGHT, WIDTH), dtype=np.float32)
    y, x = (HEIGHT - size[1]) // 2, (WIDTH - size[0]) // 2
    page[y : y + size[1], x : x + size[0]] = np.asarray(im, dtype=np.float32) / 255
    page = ndimage.gaussian_filter(page, 1.0)
    page -= page.mean()
    out: np.ndarray = (page / max(1e-6, float(np.linalg.norm(page)))).ravel()
    return out


@lru_cache(maxsize=1)
def _shapes() -> tuple[Array, Array]:
    with np.load(Path(__file__).with_name("digit_shapes.npz")) as f:
        shapes = f["shapes"].astype(np.float32)
        return shapes / np.linalg.norm(shapes, axis=1, keepdims=True), f["digits"]


def read_number(cell: Image.Image, script: str) -> Number | None:
    """The number in a cleaned cell (``clean_cell``); ``script`` is "ar" or "en"."""
    a = 1 - np.asarray(cell.convert("L"), dtype=np.float32) / 255
    # Blur joins digits: with a higher limit for ink they come apart, but thin strokes break.
    found = [n for limit in INK if (n := _read(a, script, limit))]
    if not found:
        return None
    # Broken strokes and dust look like separators: prefer the reading with the fewest.
    best = min(found, key=lambda n: (len(re.findall(r"\D", n.text)), -n.fit))
    dust = not re.fullmatch(r"\d+|\d{1,2}/\d{1,2}/\d{2,4}", best.text)
    if dust or any(n.text != best.text for n in found):
        best.lead = min(best.lead, DISAGREE)
    best.text = best.text.strip(".,/-")
    return best


def _read(a: Array, script: str, limit: float) -> Number | None:
    labels, n = ndimage.label(a > limit, np.ones((3, 3)))
    if not n or n > 24:
        return None
    where = ndimage.find_objects(labels)
    heights = [y.stop - y.start for y, _ in where]
    tall = max(heights)
    big = [i for i in range(n) if heights[i] > SMALL * tall]
    top = float(np.median([where[i][0].start for i in big]))
    bottom = float(np.median([where[i][0].stop for i in big]))
    size = max(1.0, bottom - top)
    shapes, digits = _shapes()
    mine = [k for k, d in enumerate(digits) if d.startswith(script)]
    shapes, names = shapes[mine], [str(digits[k])[2:] for k in mine]
    out, fit, lead = "", 1.0, 1.0
    for i in sorted(range(n), key=lambda i: where[i][1].start):
        y, x = where[i]
        h, w = heights[i], x.stop - x.start
        if h <= SMALL * size:
            middle = ((y.start + y.stop) / 2 - top) / size
            if h < 0.06 * size:
                continue
            if w > 1.8 * h and 0.3 < middle < 0.8:
                out += "-"
            elif middle > 0.8:
                out += "." if h < 1.5 * w else ","
            elif script == "ar" and 0.2 < middle <= 0.72 and w < 1.8 * h:
                out += "0"
                lead = min(lead, 1.0 if middle < 0.66 else 0.0)
            else:
                return None
            continue
        part = np.where(labels[y, x] == i + 1, a[y, x], 0)
        score = shapes @ glyph(part)
        best: dict[str, float] = {}
        for name, s in zip(names, score, strict=True):
            best[name] = max(best.get(name, -1.0), float(s))
        order = sorted(best.items(), key=lambda p: -p[1])
        if order[0][1] < LIKE:
            return None
        out += order[0][0]
        fit, lead = min(fit, order[0][1]), min(lead, order[0][1] - order[1][1])
    return Number(out, round(fit, 3), round(lead, 3)) if any(c.isdigit() for c in out) else None
