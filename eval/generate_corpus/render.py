"""Pillow rendering: text images, scan effects, diagrams and charts. Dev-only.

Arabic is shaped by Pillow's raqm layout engine (``features.check('raqm')`` must be True),
so rendered pixels are correct, connected Arabic - like a real scan.
"""

from __future__ import annotations

import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

from eval.generate_corpus.context import (
    FONT_IMG_AR,
    FONT_IMG_AR_BOLD,
    FONT_LATIN,
    FONT_LATIN_BOLD,
)
from eval.generate_corpus.docx_tools import has_arabic

DRAWN = "drawn_text"  # key in Image.info holding the exact text drawn (ground truth)

if not features.check("raqm"):
    raise RuntimeError("Pillow was built without libraqm; Arabic cannot be rendered correctly")


def font(size: int, *, arabic: bool, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Load a vendored font."""
    path = (
        (FONT_IMG_AR_BOLD if bold else FONT_IMG_AR)
        if arabic
        else (FONT_LATIN_BOLD if bold else FONT_LATIN)
    )
    return ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.RAQM)


def _draw_line(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    width: int,
    text: str,
    size: int,
    bold: bool = False,
    fill: str | tuple[int, int, int] = "black",
    align: str | None = None,
) -> int:
    """Draw one line, right-aligned for Arabic; return the line height."""
    ar = has_arabic(text)
    f = font(size, arabic=ar, bold=bold)
    kwargs = {"direction": "rtl", "language": "ar"} if ar else {}
    left, top, right, bottom = draw.textbbox((0, 0), text, font=f, **kwargs)  # type: ignore[arg-type]
    w = right - left
    x0, y0 = xy
    align = align or ("right" if ar else "left")
    x = x0 + width - w if align == "right" else x0 + (width - w) // 2 if align == "center" else x0
    draw.text((x - left, y0), text, font=f, fill=fill, **kwargs)  # type: ignore[arg-type]
    return int((bottom - top) * 1.55) + 4


def text_image(
    lines: list[tuple[str, int, bool]],
    *,
    width: int = 1654,
    height: int | None = None,
    margin: int = 110,
    bg: str = "white",
    align: str | None = None,
    border: bool = False,
) -> Image.Image:
    """Render ``(text, size, bold)`` lines onto a page-like image (A4 at 200 dpi by default)."""
    height = height or int(width * 1.414)
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    y = margin
    for text, size, bold in lines:
        if not text:
            y += size
            continue
        y += _draw_line(draw, (margin, y), width - 2 * margin, text, size, bold, align=align)
    if border:
        draw.rectangle([20, 20, width - 20, height - 20], outline="black", width=4)
    img.info[DRAWN] = "\n".join(t for t, _, _ in lines if t)
    return img


def scan_effect(img: Image.Image, rng: random.Random, *, strength: float = 1.0) -> Image.Image:
    """Make a clean render look scanned: grey, skewed, noisy, slightly blurred, uneven light."""
    g = img.convert("L")
    angle = rng.uniform(-2.2, 2.2) * strength
    g = g.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=245)
    arr = np.asarray(g, dtype=np.float32)
    _h, w = arr.shape
    nrng = np.random.default_rng(rng.randint(0, 2**31))
    gradient = np.linspace(0, 18 * strength, w, dtype=np.float32)[None, :]
    arr = arr * 0.88 + 18 - gradient
    arr += nrng.normal(0, 9 * strength, size=arr.shape)
    speckles = nrng.random(arr.shape) < 0.0015 * strength
    arr[speckles] = nrng.uniform(0, 90, size=int(speckles.sum()))
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "L")
    out = out.filter(ImageFilter.GaussianBlur(radius=0.6 * strength))
    if DRAWN in img.info:
        out.info[DRAWN] = img.info[DRAWN]
    return out


def save_image(img: Image.Image, path: Path, *, dpi: int = 200, quality: int = 80) -> None:
    """Save by extension with fixed metadata (JPEG quality for .jpg)."""
    ext = path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        img.convert("RGB").save(path, quality=quality, dpi=(dpi, dpi))
    elif ext in (".tif", ".tiff"):
        img.save(path, compression="tiff_lzw", dpi=(dpi, dpi))
    else:
        img.save(path, dpi=(dpi, dpi), optimize=True)


def org_chart(
    boxes: dict[str, tuple[str, str | None]], *, width: int = 1800, height: int = 1100
) -> Image.Image:
    """Draw a simple top-down org chart.

    Args:
        boxes: node_id -> (label, parent_id). Labels may contain a newline.
    """
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    levels: dict[str, int] = {}

    def level(n: str) -> int:
        if n not in levels:
            parent = boxes[n][1]
            levels[n] = 0 if parent is None else level(parent) + 1
        return levels[n]

    by_level: dict[int, list[str]] = {}
    for n in boxes:
        by_level.setdefault(level(n), []).append(n)
    pos: dict[str, tuple[int, int]] = {}
    bw, bh = 300, 120
    for lv, nodes in by_level.items():
        y = 80 + lv * 300
        # Children grouped under parents, ordered right-to-left (Arabic reading order).
        nodes.sort(
            key=lambda n: (
                list(boxes).index(boxes[n][1]) if boxes[n][1] else 0,
                list(boxes).index(n),
            )
        )
        step = width // (len(nodes) + 1)
        for i, n in enumerate(reversed(nodes), start=1):
            pos[n] = (i * step, y)
    for n, (_, parent) in boxes.items():
        if parent:
            (x1, y1), (x2, y2) = pos[parent], pos[n]
            mid = (y1 + bh + y2) // 2
            draw.line([(x1, y1 + bh), (x1, mid), (x2, mid), (x2, y2)], fill="#1f3b63", width=4)
    for n, (label, _) in boxes.items():
        x, y = pos[n]
        draw.rounded_rectangle(
            [x - bw // 2, y, x + bw // 2, y + bh],
            radius=14,
            fill="#e8f0fb",
            outline="#1f3b63",
            width=4,
        )
        ly = y + 14
        for line in label.split("\n"):
            ly += _draw_line(
                draw, (x - bw // 2 + 10, ly), bw - 20, line, 26, bold=ly == y + 14, align="center"
            )
    img.info[DRAWN] = "\n".join(label for label, _ in boxes.values())
    return img


def bar_chart(
    title: str, labels: list[str], values: list[int], *, width: int = 1400, height: int = 900
) -> Image.Image:
    """Draw a labelled vertical bar chart (values printed above bars)."""
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    _draw_line(draw, (60, 30), width - 120, title, 40, bold=True, align="center")
    left, right, top, bottom = 140, width - 80, 160, height - 140
    draw.line([(left, top), (left, bottom), (right, bottom)], fill="black", width=3)
    vmax = max(values) * 1.25
    slot = (right - left) // len(values)
    for i, (lab, v) in enumerate(zip(labels, values, strict=True)):
        x0 = left + i * slot + slot // 4
        x1 = x0 + slot // 2
        y0 = bottom - int((bottom - top) * v / vmax)
        draw.rectangle([x0, y0, x1, bottom], fill="#2f6db3")
        _draw_line(draw, (x0 - 40, y0 - 60), x1 - x0 + 80, str(v), 34, bold=True, align="center")
        _draw_line(draw, (x0 - 60, bottom + 20), x1 - x0 + 120, lab, 30, align="center")
    img.info[DRAWN] = "\n".join(
        [title, *(f"{lab} {v}" for lab, v in zip(labels, values, strict=True))]
    )
    return img


def table_image(
    rows: list[list[str]], *, col_width: int = 420, row_height: int = 90
) -> Image.Image:
    """Render a table as an image (for 'table only as picture' cases)."""
    ncols = len(rows[0])
    width, height = ncols * col_width + 40, len(rows) * row_height + 40
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    rtl = any(has_arabic(c) for c in rows[0])
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            col = ncols - 1 - c if rtl else c
            x0, y0 = 20 + col * col_width, 20 + r * row_height
            draw.rectangle(
                [x0, y0, x0 + col_width, y0 + row_height],
                fill="#dfe8f5" if r == 0 else "white",
                outline="black",
                width=2,
            )
            _draw_line(
                draw, (x0 + 12, y0 + 18), col_width - 24, cell, 30, bold=r == 0, align="center"
            )
    img.info[DRAWN] = "\n".join(" ".join(r) for r in rows)
    return img
