"""One table cell or short line, made ready for reading.

Specks of a dirty scan look like an Arabic zero, uneven light hides thin strokes, and a small
word in a wide empty cell is read badly. ``clean_cell`` keeps only the text, on white paper,
cut close and at one size. ``marks`` counts the separate marks of ink: a printed number has
one per digit or separator, so a reading with another count is doubtful.

No model. scipy comes with Docling.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage

INK = 0.78  # darker than this share of the paper is ink
MIN_HEIGHT = 8  # pixels: smaller marks are dust
FAINT = 0.93  # of the paper: paler than ink, darker than noise
CELL_HEIGHT = 40  # height of the text after cleaning
MAX_GROW = 3.0


@dataclass
class Cell:
    """The text of a cell on white paper."""

    image: Image.Image
    marks: int  # separate marks of ink, dust left out
    beside: int  # marks taken away that stood on the line of the text: dust, or a lost zero
    box: tuple[int, int, int, int]  # of the text, in the pixels of the original


def faint_ink(im: Image.Image) -> bool:
    """Something too pale to read stands in a cell that has no clear ink."""
    a = ndimage.uniform_filter(np.asarray(im.convert("L"), dtype=np.float32), 7, mode="nearest")
    a = a[4:-4, 4:-4]  # what is left of a table line
    if min(a.shape, default=0) < MIN_HEIGHT:
        return False
    paper = float(np.median(a))
    labels, _ = ndimage.label(a < FAINT * paper)
    return any(
        b[0].stop - b[0].start >= 2 * MIN_HEIGHT and b[1].stop - b[1].start >= 2 * MIN_HEIGHT
        for b in ndimage.find_objects(labels)
    )


def clean_cell(im: Image.Image, height: int = CELL_HEIGHT, pad: int = 14) -> Cell | None:
    """Only the text of ``im``; None when there is none."""
    a = np.asarray(im.convert("L"), dtype=np.float32)
    if min(a.shape) < MIN_HEIGHT:
        return None
    paper = ndimage.uniform_filter(
        ndimage.grey_dilation(a, size=(1, 15)), size=(9, 61), mode="nearest"
    )
    a = np.clip(a / np.maximum(paper, 1), 0, 1)
    labels, n = ndimage.label(a < INK, np.ones((3, 3)))
    if not n:
        return None
    where = ndimage.find_objects(labels)
    rows = [(b[0].start, b[0].stop) for b in where]
    cols = [(b[1].start, b[1].stop) for b in where]
    tall = [y1 - y0 for y0, y1 in rows]
    size = max(tall)
    if size < MIN_HEIGHT:
        return None
    big = [i for i in range(n) if tall[i] >= 0.45 * size or cols[i][1] - cols[i][0] >= 0.6 * size]
    keep = set(big)
    top, bottom = min(rows[i][0] for i in big), max(rows[i][1] for i in big)

    def gap(p: tuple[int, int], q: tuple[int, int]) -> int:
        return max(p[0] - q[1], q[0] - p[1], 0)

    # Small marks belong to the text when they stand next to it: dots, separators, zeros. A
    # zero may stand next to another zero, so look again until nothing is added.
    dust = 0.12 * size
    grown = True
    while grown:
        grown = False
        for i in range(n):
            if i in keep or min(tall[i], cols[i][1] - cols[i][0]) < dust:
                continue
            if rows[i][0] < top - 0.35 * size or rows[i][1] > bottom + 0.35 * size:
                continue
            if any(
                gap(cols[i], cols[j]) <= 0.7 * size and gap(rows[i], rows[j]) <= 0.5 * size
                for j in keep
            ):
                keep.add(i)
                grown = True
    left, right = min(cols[i][0] for i in keep), max(cols[i][1] for i in keep)
    beside = sum(
        i not in keep
        and tall[i] >= dust
        and rows[i][0] >= top
        and rows[i][1] <= bottom
        and gap(cols[i], (left, right)) <= 1.5 * size
        for i in range(n)
    )
    away = ndimage.binary_dilation(
        ~np.isin(labels, [i + 1 for i in keep]) & (labels > 0), iterations=3
    )
    text = np.isin(labels, [i + 1 for i in keep])
    black = float(np.percentile(a[text], 15))
    a[away & ~text] = 1
    x0, x1 = min(cols[i][0] for i in keep), max(cols[i][1] for i in keep)
    y0, y1 = min(rows[i][0] for i in keep), max(rows[i][1] for i in keep)
    a = a[max(0, y0 - 3) : y1 + 3, max(0, x0 - 3) : x1 + 3]
    a = np.clip((a - black) / max(0.1, 0.96 - black), 0, 1)
    out = Image.fromarray((a * 255).astype(np.uint8))
    lines = max(1, round((y1 - y0) / max(size, 1)))
    k = min(MAX_GROW, height * lines / (y1 - y0))
    out = out.resize(
        (max(1, round(out.width * k)), max(1, round(out.height * k))), Image.Resampling.LANCZOS
    )
    done = ImageOps.expand(out, pad, 255).convert("RGB")
    return Cell(done, len(keep), beside, (x0, y0, x1, y1))
