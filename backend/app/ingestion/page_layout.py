"""Scanned-page preparation for OCR: clean the image, find columns, tables and headings.

Pure numpy/Pillow, no model. The OCR engine reads one block at a time, so dense pages keep
their resolution, columns are read right-to-left on Arabic pages, and ruled tables come back
as rows and cells instead of loose lines.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image, ImageFilter, ImageOps

Array = np.ndarray[Any, Any]

ANALYSIS_WIDTH = 1000  # pixels used to look for structure
# degrees. Turning a page blurs it a little: at 0.4 it cost more than it gave, from 1.5 it helps
MIN_SKEW, MAX_SKEW = 0.7, 5.0
MAX_CELLS = 400
MIN_COLUMN_LINES = 3


@dataclass
class Region:
    """One block of the page, in reading order."""

    kind: str  # text | table
    box: tuple[int, int, int, int]
    #: table: x and y positions of the ruling lines (page pixels)
    xs: list[int] = field(default_factory=list)
    ys: list[int] = field(default_factory=list)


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
    if not a:
        return im, 0.0
    fill = int(np.percentile(np.asarray(im.convert("L")), 90))
    level = im.convert("L").rotate(a, resample=Image.Resampling.BICUBIC, fillcolor=fill)
    return level.convert("RGB"), a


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
                out.append(Region("table", (xs[0], top, xs[-1], bottom), xs, list(group)))
        group = [y] if y is not None else []
    return out


def _bands(page: Array, box: tuple[int, int, int, int], gap: int) -> list[tuple[int, int]]:
    x0, y0, x1, y1 = box
    rows = page[y0:y1, x0:x1].sum(axis=1) > max(1, 0.002 * (x1 - x0))
    return [(y0 + a, y0 + b) for a, b in _merge(_runs(rows), gap) if b - a >= 4]


def _gutter(page: Array, box: tuple[int, int, int, int]) -> int | None:
    """x of an empty vertical strip that separates two columns of text."""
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
    return x


def analyse(im: Image.Image, *, rtl: bool = True) -> list[Region]:
    """Regions of a level page in reading order."""
    k = min(1.0, ANALYSIS_WIDTH / im.width)
    small = im.convert("L").resize((int(im.width * k), int(im.height * k)))
    page = ink(small)
    h, w = page.shape
    tables = find_tables(page)
    text = page.copy()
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
            x = _gutter(page, part)
            if x is None:
                continue
            left = _tight(page, (x0, part[1], x, part[3]))
            right = _tight(page, (x, part[1], x1, part[3]))
            pair = [right, left] if rtl else [left, right]
            before = _columns(page, (x0, y0, x1, part[1]), rtl)
            after = _columns(page, (x0, part[3], x1, y1), rtl)
            return [*before, *(Region("text", b) for b in pair), *after]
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
    read: Callable[[Image.Image], str],
    *,
    rtl: bool = True,
    max_pixels: int = 2_400_000,
) -> list[dict[str, Any]]:
    """OCR blocks (``paragraph`` / ``table`` with ``rows``) in reading order."""
    blocks: list[dict[str, Any]] = []
    regions = analyse(im, rtl=rtl)
    if len(regions) == 1 and regions[0].kind == "text":
        # nothing to separate: strips lose the context of the lines (55 real pages, Nuqta:
        # 8.9 % wrong characters in strips, 8.4 % read whole)
        text = read(im).strip()
        return [{"kind": "paragraph", "text": text, "ocr": True}] if text else []
    for r in regions:
        cells = (len(r.xs) - 1) * (len(r.ys) - 1)
        if r.kind == "table" and 0 < cells <= MAX_CELLS:
            rows = _read_table(im, r, read, rtl)
            if any(any(c for c in row) for row in rows):
                blocks.append({"kind": "table", "rows": rows, "ocr": True})
            continue
        parts = [read(im.crop(b)).strip() for b in strips(im, r.box, max_pixels)]
        text = "\n".join(p for p in parts if p)
        if text:
            blocks.append({"kind": "paragraph", "text": text, "ocr": True})
    return blocks


def _read_table(
    im: Image.Image, r: Region, read: Callable[[Image.Image], str], rtl: bool
) -> list[list[str]]:
    rows = []
    for y0, y1 in zip(r.ys, r.ys[1:], strict=False):
        row = []
        for x0, x1 in zip(r.xs, r.xs[1:], strict=False):
            pad = max(3, int(0.004 * im.width))
            box = (x0 + pad, y0 + pad, x1 - pad, y1 - pad)
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                row.append("")
                continue
            cell = im.crop(box)
            mask = ink(cell)
            row.append(" ".join(read(cell).split()) if mask.mean() > 0.002 else "")
        rows.append(row[::-1] if rtl else row)
    return rows
