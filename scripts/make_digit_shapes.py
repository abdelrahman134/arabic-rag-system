"""Draw the digits of free fonts for backend/app/ingestion/digit_shapes.py.

    python scripts/make_digit_shapes.py FONT.ttf [FONT.ttf ...]

Only fonts with a free licence (OFL, Bitstream Vera, GPL with font exception). The file holds
small grey pictures of the digits, not the fonts.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.ingestion.digit_shapes import SCALE, glyph  # noqa: E402

SETS = {"ar": "٠١٢٣٤٥٦٧٨٩/", "en": "0123456789/"}


def draw(font: ImageFont.FreeTypeFont, char: str) -> np.ndarray | None:
    im = Image.new("L", (220, 220), 0)
    ImageDraw.Draw(im).text((60, 40), char, font=font, fill=255)
    box = im.getbbox()
    return None if box is None else np.asarray(im.crop(box), dtype=np.float32) / 255


def shapes(paths: list[str]) -> tuple[np.ndarray, list[str]]:
    seen, names = [], []
    for path in paths:
        font = ImageFont.truetype(path, 96)
        missing = draw(font, "\U000e0fff")
        for script, digits in SETS.items():
            for value, char in enumerate(digits):
                if script == "ar" and value == 0:
                    continue  # a dot: read by its size and place
                a = draw(font, char)
                if a is None or (missing is not None and a.shape == missing.shape and np.allclose(a, missing)):
                    continue
                g, name = glyph(a), f"{script}{value if value < 10 else char}"
                if all(n != name or float(s @ g) < 0.985 for s, n in zip(seen, names, strict=True)):
                    seen.append(g)
                    names.append(name)
    return np.array(seen), names


if __name__ == "__main__":
    found, names = shapes(sys.argv[1:])
    out = ROOT / "backend/app/ingestion/digit_shapes.npz"
    np.savez_compressed(out, shapes=np.round(found * SCALE).clip(-127, 127).astype(np.int8), digits=np.array(names))
    print(len(names), "shapes,", out.stat().st_size // 1024, "KB")
