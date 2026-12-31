"""Scanned-page preparation for OCR: clean the image, find columns, tables and headings.

Pure numpy/Pillow, no model. The OCR engine reads one block at a time, so dense pages keep
their resolution, columns are read right-to-left on Arabic pages, and ruled tables come back
as rows and cells instead of loose lines. A number that could not be confirmed is named, so a
wrong one is not taken for a fact.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from scipy import ndimage

from app.ingestion.cell_reading import Reader, arabic, numbers_in, odd_points, read_cells, seen

Array = np.ndarray[Any, Any]

ANALYSIS_WIDTH = 1000  # pixels used to look for structure
# degrees. Turning a page blurs it a little: at 0.4 it cost more than it gave, from 1.5 it helps
MIN_SKEW, MAX_SKEW = 0.7, 5.0
MAX_CELLS = 400
MIN_COLUMN_LINES = 3
UNSURE = 0.5  # the OCR model gave a digit less than this: the number is doubtful
DUST = 4  # pixels at ANALYSIS_WIDTH
STAMP_SIDE = 0.06  # smallest stamp or signature, as a share of the page width
COLOURED = 0.14  # ink is coloured when its colour channels differ by this share


@dataclass
class Region:
    """One block of the page, in reading order."""

    kind: str  # text | table
    box: tuple[int, int, int, int]
    #: table: x and y positions of the ruling lines (page pixels)
    xs: list[int] = field(default_factory=list)
    ys: list[int] = field(default_factory=list)
    #: table: cells without lines between them, as (first row, first column, last row, last
    #: column), counted from the top left
    merged: list[tuple[int, int, int, int]] = field(default_factory=list)
    #: text: this block and the next stand side by side
    first_of_pair: bool = False


# ------------------------------------------------------------------ image clean-up
def ink(im: Image.Image) -> Array:
    """True where there is ink; the local background removes uneven light."""
    g = im.convert("L")
    bg = g.resize((max(1, g.width // 16), max(1, g.height // 16))).filter(ImageFilter.MaxFilter(5))
    back = np.asarray(bg.filter(ImageFilter.GaussianBlur(2)).resize(g.size), dtype=np.float32)
    a = np.asarray(g, dtype=np.float32) / np.maximum(back, 1.0)
    return a < 0.72


def skew_angle(im: Image.Image) -> float:
    """Degrees to rotate the page counter-clockwise so that text lines are level."""
    # Only the middle of the page: the dark edge of a scanned book is no text line.
    w, h = im.size
    im = im.crop((int(0.12 * w), int(0.1 * h), int(0.88 * w), int(0.9 * h)))
    k = min(1.0, ANALYSIS_WIDTH / im.width)
    small = im.convert("L").resize((int(im.width * k), int(im.height * k)))
    page = Image.fromarray((ink(small) * 255).astype(np.uint8))

    def sharpness(deg: float) -> float:
        rows = np.asarray(page.rotate(deg, fillcolor=0), dtype=np.float32).sum(axis=1)
        return float(np.square(np.diff(rows)).sum())

    best = max(np.arange(-MAX_SKEW, MAX_SKEW + 0.01, 0.5), key=sharpness)
    best = max(np.arange(best - 0.4, best + 0.41, 0.1), key=sharpness)
    if abs(best) < MIN_SKEW or sharpness(best) < 1.05 * sharpness(0.0):
        return 0.0
    return round(float(best), 2)


def deskew(im: Image.Image) -> tuple[Image.Image, float]:
    """Level page and the angle used."""
    a = skew_angle(im)
    return turn(im, a), a


def turn(im: Image.Image, degrees: float) -> Image.Image:
    """Turned counter-clockwise on paper of the same brightness."""
    if not degrees:
        return im
    fill = int(np.percentile(np.asarray(im.convert("L")), 90))
    level = im.convert("L").rotate(degrees, resample=Image.Resampling.BICUBIC, fillcolor=fill)
    return level.convert("RGB")


def lift_stamps(im: Image.Image) -> tuple[Image.Image, list[tuple[int, int, int, int]]]:
    """The page without coloured stamps and signatures that lie over dark text, and where they
    were. Coloured text that covers nothing stays as it is; grey scans are not changed.

    Coloured ink still reflects its own colour, black ink nothing: in the brightest of the
    three channels a blue stamp is grey and the text under it black.
    """
    if im.mode != "RGB":
        return im, []
    a = np.asarray(im, dtype=np.float32)
    even = ndimage.uniform_filter(a, size=(3, 3, 1))
    apart = even.max(2) - even.min(2)
    colour = ndimage.binary_opening(apart > np.maximum(30, COLOURED * even.max(2)))
    if colour.mean() < 1e-4:
        return im, []
    reach = max(3, im.width // 120)
    k = 4  # look for the coloured areas on a smaller page
    small = colour[::k, ::k]
    near = ndimage.binary_dilation(small, iterations=max(1, reach // k))
    labels, _ = ndimage.label(near)
    bright = a.max(2)
    paper = float(np.percentile(bright, 60))
    black = (bright < 0.45 * paper) & ~colour
    out, boxes = np.asarray(im.convert("L"), dtype=np.float32).copy(), []
    for i, where in enumerate(ndimage.find_objects(labels), start=1):
        rows, cols = (
            slice(s.start * k, min(n, s.stop * k)) for s, n in zip(where, colour.shape, strict=True)
        )
        high, wide = rows.stop - rows.start, cols.stop - cols.start
        if high > 0.6 * im.height and wide > 0.6 * im.width:
            return im, []  # the paper itself is coloured: colour shows nothing here
        if max(high, wide) < STAMP_SIDE * im.width:  # stains, JPEG noise
            continue
        inside = np.kron(ndimage.binary_fill_holes(labels[where] == i), np.ones((k, k), bool))
        inside = inside[: rows.stop - rows.start, : cols.stop - cols.start]
        ink_of = colour[rows, cols] & inside
        if (black[rows, cols] & inside).sum() < 0.05 * ink_of.sum():
            continue  # coloured text or a picture, nothing under it
        part = bright[rows, cols]
        free = part[inside & ~ink_of & ~black[rows, cols]]
        here = float(np.median(free)) if free.size else paper  # the paper may be shaded
        level = float(np.percentile(part[ink_of], 40))
        lifted = np.minimum(part * here / max(1.0, 0.9 * level), here)
        close = ndimage.binary_dilation(ink_of, iterations=6)
        out[rows, cols] = np.where(close, lifted, out[rows, cols])
        boxes.append((cols.start, rows.start, cols.stop, rows.stop))
    if not boxes:
        return im, []
    return Image.fromarray(out.astype(np.uint8)).convert("RGB"), boxes


def denoise(im: Image.Image) -> Image.Image:
    """Remove speckles (3x3 median)."""
    return im.convert("L").filter(ImageFilter.MedianFilter(3)).convert("RGB")


def flatten_light(im: Image.Image) -> Image.Image:
    """Even out the background and stretch the contrast."""
    g = im.convert("L")
    bg = g.resize((max(1, g.width // 16), max(1, g.height // 16))).filter(ImageFilter.MaxFilter(5))
    back = np.asarray(bg.filter(ImageFilter.GaussianBlur(2)).resize(g.size), dtype=np.float32)
    a = np.clip(np.asarray(g, dtype=np.float32) / np.maximum(back, 1.0) * 255, 0, 255)
    return ImageOps.autocontrast(Image.fromarray(a.astype(np.uint8)), cutoff=(1, 0)).convert("RGB")


def defects(im: Image.Image) -> dict[str, float]:
    """How poor a scan is: ``specks`` (share of the ink that is dust), ``shade`` (how uneven
    the paper is) and ``contrast`` (paper minus ink, 0..1)."""
    g = im.convert("L")
    k = min(1.0, 1600 / g.width)
    g = g.resize((max(1, int(g.width * k)), max(1, int(g.height * k))))
    w, h = g.size
    g = g.crop((int(0.08 * w), int(0.08 * h), int(0.92 * w), int(0.92 * h)))  # not the edges
    dark = ink(g)
    clean = ink(g.filter(ImageFilter.MedianFilter(3)))
    a = np.asarray(g, dtype=np.float32) / 255
    paper = np.asarray(g.resize((12, 12), Image.Resampling.BOX).filter(ImageFilter.MaxFilter(3)))
    light = float(np.median(a[~dark])) if (~dark).any() else 1.0
    black = float(np.median(a[dark])) if dark.any() else 0.0
    return {
        "specks": round(float((dark & ~clean).sum() / max(1, dark.sum())), 3),
        "shade": round(float(np.percentile(paper, 95) - np.percentile(paper, 5)) / 255, 3),
        "contrast": round(light - black, 3),
    }


def line_height(im: Image.Image) -> int:
    """Median height of the ink of a text line in pixels (0: no text found)."""
    rows = ink(im).sum(axis=1) > max(1, 0.002 * im.width)
    heights = sorted(b - a for a, b in _runs(rows) if b - a >= 8)
    return heights[len(heights) // 2] if heights else 0


# ------------------------------------------------------------------ structure
def _runs(mask: Array) -> list[tuple[int, int]]:
    """[start, end) of the True runs."""
    edge = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(edge[::2], edge[1::2], strict=True)]


def _longest_run(a: Array) -> Array:
    """Longest run of True in every row."""
    best = np.zeros(a.shape[0], dtype=np.int32)
    cur = np.zeros(a.shape[0], dtype=np.int32)
    for col in a.T:
        cur = np.where(col, cur + 1, 0)
        best = np.maximum(best, cur)
    return best


def _merge(runs: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in runs:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def find_tables(page: Array) -> list[Region]:
    """Ruled tables: at least three horizontal and two vertical lines that cross."""
    h, w = page.shape
    # one pixel of tolerance keeps slightly broken lines together
    solid = page | np.roll(page, 1, axis=0)
    rows = _runs(_longest_run(solid) >= 0.25 * w)
    lines = [(a + b) // 2 for a, b in _merge(rows, 3) if b - a <= 0.012 * h + 3]
    out: list[Region] = []
    group: list[int] = []
    for y in [*lines, None]:
        if y is not None and (not group or y - group[-1] <= 0.12 * h):
            group.append(y)
            continue
        if len(group) >= 3:
            top, bottom = group[0], group[-1]
            band = page[top : bottom + 1]
            upright = band | np.roll(band, 1, axis=1)
            cols = _runs(_longest_run(upright.T) >= 0.6 * (bottom - top))
            xs = [(a + b) // 2 for a, b in _merge(cols, 4)]
            if len(xs) >= 2 and xs[-1] - xs[0] > 0.2 * w:
                ys = list(group)
                box = (xs[0], top, xs[-1], bottom)
                out.append(Region("table", box, xs, ys, merged_cells(page, xs, ys)))
        group = [y] if y is not None else []
    return out


def _line_between(page: Array, x0: int, y0: int, x1: int, y1: int) -> bool:
    """Is there a ruling line along the longer side of this thin box?"""
    part = page[max(0, y0) : y1, max(0, x0) : x1]
    along = part.any(axis=0) if x1 - x0 > y1 - y0 else part.any(axis=1)
    runs = _merge(_runs(along), 3)
    return max((b - a for a, b in runs), default=0) >= 0.6 * len(along)


def merged_cells(page: Array, xs: list[int], ys: list[int]) -> list[tuple[int, int, int, int]]:
    """Cells of a ruled table that have no line between them."""
    rows, cols, near = len(ys) - 1, len(xs) - 1, 3
    group = {(r, c): (r, c) for r in range(rows) for c in range(cols)}

    def root(a: tuple[int, int]) -> tuple[int, int]:
        while group[a] != a:
            a = group[a]
        return a

    for r in range(rows):
        for c in range(cols):
            x0, x1, y0, y1 = xs[c] + near, xs[c + 1] - near, ys[r] + near, ys[r + 1] - near
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            if c + 1 < cols and not _line_between(page, x1, y0, x1 + 2 * near + 1, y1):
                group[root((r, c + 1))] = root((r, c))
            if r + 1 < rows and not _line_between(page, x0, y1, x1, y1 + 2 * near + 1):
                group[root((r + 1, c))] = root((r, c))
    parts: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for a in group:
        parts.setdefault(root(a), []).append(a)
    out = []
    for cells in parts.values():
        r0, c0 = min(r for r, _ in cells), min(c for _, c in cells)
        r1, c1 = max(r for r, _ in cells), max(c for _, c in cells)
        # Only a full rectangle is one cell; anything else is a broken line.
        if len(cells) > 1 and len(cells) == (r1 - r0 + 1) * (c1 - c0 + 1):
            out.append((r0, c0, r1, c1))
    return sorted(out)


def _bands(page: Array, box: tuple[int, int, int, int], gap: int) -> list[tuple[int, int]]:
    x0, y0, x1, y1 = box
    rows = page[y0:y1, x0:x1].sum(axis=1) > max(1, 0.002 * (x1 - x0))
    return [(y0 + a, y0 + b) for a, b in _merge(_runs(rows), gap) if b - a >= 4]


def _gutter(page: Array, box: tuple[int, int, int, int]) -> tuple[int, int] | None:
    """(x, width) of an empty vertical strip that separates two columns of text."""
    x0, y0, x1, y1 = box
    w = x1 - x0
    # a stamp or a speck may touch the strip: allow a little ink
    clear = page[y0:y1, x0:x1].mean(axis=0) < 0.002
    best = None
    for a, b in _runs(clear):
        if b - a < 0.018 * page.shape[1] or a < 0.2 * w or b > 0.8 * w:
            continue
        if best is None or b - a > best[1] - best[0]:
            best = (a, b)
    if best is None:
        return None
    x = x0 + (best[0] + best[1]) // 2
    for side in ((x0, y0, x, y1), (x, y0, x1, y1)):
        if len(_bands(page, side, 1)) < MIN_COLUMN_LINES:
            return None
    return x, best[1] - best[0]


def _no_dust(page: Array) -> Array:
    """Without small marks that stand alone: one speck between two columns must not join them."""
    labels, n = ndimage.label(page, np.ones((3, 3)))
    if not n:
        return page.copy()
    small = [
        i
        for i, (y, x) in enumerate(ndimage.find_objects(labels), start=1)
        if max(y.stop - y.start, x.stop - x.start) <= DUST
    ]
    dust = np.isin(labels, small)
    if not (page & ~dust).any():
        return page.copy()
    away = ndimage.distance_transform_edt(~(page & ~dust))
    nearest = ndimage.minimum(away, labels, small) if small else []
    alone = [i for i, d in zip(small, nearest, strict=True) if d > 2 * DUST]
    return page & ~np.isin(labels, alone)


def analyse(im: Image.Image, *, rtl: bool = True) -> list[Region]:
    """Regions of a level page in reading order."""
    k = min(1.0, ANALYSIS_WIDTH / im.width)
    small = im.convert("L").resize((int(im.width * k), int(im.height * k)))
    page = ink(small)
    h, w = page.shape
    tables = find_tables(page)
    text = _no_dust(page)
    for t in tables:
        x0, y0, x1, y1 = t.box
        text[max(0, y0 - 3) : y1 + 4, max(0, x0 - 3) : x1 + 4] = False
    regions: list[Region] = []
    stops = [0, *(y for t in tables for y in (t.box[1], t.box[3])), h]
    for i in range(0, len(stops), 2):
        regions += _columns(text, (0, stops[i], w, stops[i + 1]), rtl)
        if i // 2 < len(tables):
            regions.append(tables[i // 2])
    for r in regions:
        x0, y0, x1, y1 = (int(v / k) for v in r.box)
        pad = int(8 / k) if r.kind == "text" else 0
        r.box = (
            max(0, x0 - pad),
            max(0, y0 - pad),
            min(im.width, x1 + pad),
            min(im.height, y1 + pad),
        )
        r.xs, r.ys = [int(x / k) for x in r.xs], [int(y / k) for y in r.ys]
    return regions


def _columns(page: Array, box: tuple[int, int, int, int], rtl: bool) -> list[Region]:
    """Split a horizontal slice into full-width parts and column pairs."""
    x0, y0, x1, y1 = box
    bands = _bands(page, box, 1)
    if not bands:
        return []
    heights = sorted(b - a for a, b in bands)
    line = heights[len(heights) // 2]
    whole = (x0, bands[0][0], x1, bands[-1][1])
    # A heading above the columns closes the gutter: look for the longest run of lines that
    # has one, from any starting line.
    n = len(bands)
    for size in range(n, MIN_COLUMN_LINES - 1, -1):
        for i in range(n - size + 1):
            part = (x0, bands[i][0], x1, bands[i + size - 1][1])
            found = _gutter(page, part)
            if found is None:
                continue
            # A centred line above or below may have a space between words just there: without
            # it the strip is clearly wider.
            first, last = i, i + size - 1
            while last - first >= MIN_COLUMN_LINES:
                shorter = [
                    (g, a, b)
                    for a, b in ((first, last - 1), (first + 1, last))
                    if (g := _gutter(page, (x0, bands[a][0], x1, bands[b][1])))
                ]
                g, a, b = max(shorter, key=lambda o: o[0][1], default=(found, first, last))
                if g[1] < 1.25 * found[1]:
                    break
                found, first, last = g, a, b
            x = found[0]
            part = (x0, bands[first][0], x1, bands[last][1])
            left = _tight(page, (x0, part[1], x, part[3]))
            right = _tight(page, (x, part[1], x1, part[3]))
            pair = [right, left] if rtl else [left, right]
            before = _columns(page, (x0, y0, x1, part[1]), rtl)
            after = _columns(page, (x0, part[3], x1, y1), rtl)
            columns = [Region("text", pair[0], first_of_pair=True), Region("text", pair[1])]
            return [*before, *columns, *after]
        if n - size > 12:  # columns start near the top or not at all
            break
    del line
    return [Region("text", _tight(page, whole))]


def _tight(page: Array, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    a = page[y0:y1, x0:x1]
    ys, xs = np.flatnonzero(a.any(axis=1)), np.flatnonzero(a.sum(axis=0) > 1)
    if not len(ys) or not len(xs):
        return box
    return x0 + int(xs[0]), y0 + int(ys[0]), x0 + int(xs[-1]) + 1, y0 + int(ys[-1]) + 1


def strips(
    im: Image.Image, box: tuple[int, int, int, int], max_pixels: int
) -> list[tuple[int, int, int, int]]:
    """Cut a tall block between text lines so that no part has to be shrunk."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if w * h <= max_pixels or h < 200:
        return [box]
    # Equal parts: a greedy cut can leave a last strip of one line, which engines misread.
    most = max(200, int(max_pixels / w))
    want = h / math.ceil(h / (0.9 * most))
    empty = _runs(ink(im.crop(box)).sum(axis=1) <= max(1, 0.002 * w))
    middles = [(a + b) // 2 for a, b in empty if b - a >= 3]
    out, start, k = [], 0, 1
    while h - start > most or k * want < h - 1:
        near = [m for m in middles if start + want / 2 < m <= start + most]
        cut = min(near, key=lambda m: abs(m - k * want), default=min(start + most, int(k * want)))
        k += 1
        if h - cut < 20:
            break
        out.append((x0, y0 + start, x1, y0 + cut))
        start = cut
    out.append((x0, y0 + start, x1, y1))
    return out


# ------------------------------------------------------------------ reading
def read_page(
    im: Image.Image,
    read: Reader,
    *,
    rtl: bool = True,
    max_pixels: int = 2_400_000,
    check: Reader | None = None,
    plain: Image.Image | None = None,
    stamps: Sequence[tuple[int, int, int, int]] = (),
) -> list[dict[str, Any]]:
    """OCR blocks (``paragraph`` / ``table`` with ``rows``) in reading order.

    ``rtl`` is only the first guess: what was read decides the order of columns. ``check`` is a
    second engine for numbers in table cells. ``plain`` is the page without the ``stamps``: it is
    the one that is read, and the lines that a stamp covers are read once more as they were.
    A block names its ``doubtful`` numbers; a table also its ``unclear`` cells (row, column).
    """
    page = im if plain is None else plain
    regions = analyse(page, rtl=rtl)
    blocks: list[dict[str, Any] | None] = []
    for r in regions:
        cells = (len(r.xs) - 1) * (len(r.ys) - 1)
        if r.kind == "table" and 0 < cells <= MAX_CELLS:
            blocks.append(_read_table(page, r, read, check))
            continue
        # One block is read in one piece: strips lose the context of the lines (55 real pages,
        # Nuqta: 8.9 % wrong characters in strips, 8.4 % whole). Always without the margins:
        # their noise makes Tesseract useless on dirty scans.
        boxes = [r.box] if len(regions) == 1 else strips(page, r.box, max_pixels)
        parts = [seen(read(page.crop(b))) for b in boxes]
        text = "\n".join(p.text for p in parts if p.text)
        doubtful = [n for p in parts for n, sure in p.numbers.items() if sure < UNSURE]
        for stamp in stamps:
            if text and (band := _band_under(page, r.box, stamp)):
                doubtful += _differ(text, seen(read(im.crop(band))).text)
        if text:
            block = {"kind": "paragraph", "text": text, "ocr": True}
            if doubtful:
                block["doubtful"] = list(dict.fromkeys(doubtful))
            blocks.append(block)
        else:
            blocks.append(None)
    said = " ".join(_words(b) for b in blocks if b)
    right_to_left = arabic(said, rtl)
    for i, r in enumerate(regions[:-1]):
        if r.first_of_pair and right_to_left != rtl:
            blocks[i], blocks[i + 1] = blocks[i + 1], blocks[i]
    for b in blocks:
        if b and b["kind"] == "table" and arabic(_words(b), right_to_left):
            last = len(b["rows"][0]) - 1
            b["rows"] = [row[::-1] for row in b["rows"]]
            if b.get("unclear"):
                b["unclear"] = sorted([y, last - x] for y, x in b["unclear"])
    return [b for b in blocks if b]


def _words(block: dict[str, Any]) -> str:
    return block.get("text") or " ".join(c for row in block["rows"] for c in row)


def _band_under(
    page: Image.Image, box: tuple[int, int, int, int], stamp: tuple[int, int, int, int]
) -> tuple[int, int, int, int] | None:
    """The text lines of a block that a stamp touches."""
    x0, y0, x1, y1 = box
    if stamp[0] >= x1 or stamp[2] <= x0 or stamp[1] >= y1 or stamp[3] <= y0:
        return None
    rows = ink(page.crop(box)).sum(axis=1) > max(1, 0.002 * (x1 - x0))
    lines = [(y0 + a, y0 + b) for a, b in _merge(_runs(rows), 3)]
    hit = [(a, b) for a, b in lines if b > stamp[1] and a < stamp[3]]
    if not hit:
        return None
    return x0, max(0, hit[0][0] - 8), x1, min(page.height, hit[-1][1] + 8)


def _differ(text: str, again: str) -> list[str]:
    """Numbers of a second reading that the text does not have, and what it has instead."""

    def bare(n: str) -> str:
        return re.sub(r"\D", "", n)

    have = numbers_in(text)
    known = {bare(n) for n in have}
    lost = [n for n in numbers_in(again) if bare(n) not in known]
    instead = [
        n for n in have if any(SequenceMatcher(None, bare(n), bare(x)).ratio() >= 0.6 for x in lost)
    ]
    return lost + instead


def _read_table(
    im: Image.Image, r: Region, read: Reader, check: Reader | None
) -> dict[str, Any] | None:
    """Rows from the top, columns from the left. A merged cell stands in every place it covers."""
    n_rows, n_cols = len(r.ys) - 1, len(r.xs) - 1
    merged = {(m[0], m[1]): m for m in r.merged}
    inside = {
        (y, x) for m in r.merged for y in range(m[0], m[2] + 1) for x in range(m[1], m[3] + 1)
    }
    pad = max(3, int(0.004 * im.width))
    places, crops = [], []
    for y in range(n_rows):
        for x in range(n_cols):
            if (y, x) in inside and (y, x) not in merged:
                continue
            m = merged.get((y, x), (y, x, y, x))
            box = (r.xs[x] + pad, r.ys[y] + pad, r.xs[m[3] + 1] - pad, r.ys[m[2] + 1] - pad)
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                continue
            places.append(m)
            crops.append(im.crop(box))
    rows = [[""] * n_cols for _ in range(n_rows)]
    unclear, doubtful = [], []
    for m, cell in zip(places, read_cells(crops, read, check), strict=True):
        for y in range(m[0], m[2] + 1):
            for x in range(m[1], m[3] + 1):
                rows[y][x] = cell.text
                if cell.unclear:
                    unclear.append([y, x])
        if cell.unclear:
            doubtful += numbers_in(cell.text)
    if not any(c for row in rows for c in row):
        return None
    for x in range(n_cols):
        for y in odd_points([row[x] for row in rows]):
            if [y, x] not in unclear:
                unclear.append([y, x])
                doubtful += numbers_in(rows[y][x])
    block: dict[str, Any] = {"kind": "table", "rows": rows, "ocr": True}
    if (heads := _heading_rows(r.merged, n_rows, n_cols)) > 1:
        block["header_rows"] = heads
    if unclear:
        block["unclear"] = sorted(unclear)
    if doubtful:
        block["doubtful"] = list(dict.fromkeys(doubtful))
    return block


def _heading_rows(merged: list[tuple[int, int, int, int]], n_rows: int, n_cols: int) -> int:
    """Rows of a heading that merged cells tie together (1: nothing to say)."""
    top = 1 if (0, 0, 0, n_cols - 1) in merged else 0  # a title over the whole table
    last = top
    for y0, x0, y1, x1 in merged:
        if y0 == top:
            last = max(last, y1, top + (x1 > x0))
    return last - top + 1 if last < n_rows - 1 else 1
