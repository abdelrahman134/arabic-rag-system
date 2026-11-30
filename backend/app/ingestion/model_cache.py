"""Cache OCR and vision outputs by image content (incremental ingestion).

The key covers the engine name, the code and settings that shape its output
(``ocr.py`` source + the OCR/VLM settings section, via the fingerprint helpers), and the
image's pixels. Any change to the engine, its prompt or its settings therefore misses the
cache, and an unchanged image is never sent through a 30-100 s CPU model twice.

Failures are not cached. Cache read/write errors never fail ingestion: the engine is
simply called.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from PIL import Image

from app.core.settings import Settings
from app.db.models import ModelOutputCache
from app.db.session import session_scope
from app.ingestion.fingerprint import settings_hash, source_hash
from app.ingestion.ocr import Describer, OCREngine, OCRResult

logger = logging.getLogger(__name__)


def image_digest(image: Image.Image) -> str:
    """SHA-256 over mode, size and every pixel."""
    h = hashlib.sha256(f"{image.mode}|{image.size}".encode())
    h.update(image.tobytes())
    return h.hexdigest()


def _key(kind: str, name: str, settings: Settings, section: str, *parts: str) -> str:
    version = f"{source_hash(('ingestion/ocr.py',))}|{settings_hash(settings, (section,))}"
    return hashlib.sha256("|".join((kind, name, version, *parts)).encode()).hexdigest()


def _get(settings: Settings, key: str) -> OCRResult | None:
    try:
        with session_scope(settings) as s:
            row = s.get(ModelOutputCache, key)
            if row is None:
                return None
            out: dict[str, Any] = row.output
            return OCRResult(
                out["text"], out["engine"], 0.0, {**out.get("meta", {}), "cached": True}
            )
    except Exception as exc:
        logger.warning("model cache read failed", extra={"reason": str(exc)[:200]})
        return None


def _put(settings: Settings, key: str, r: OCRResult) -> None:
    try:
        with session_scope(settings) as s:
            s.merge(
                ModelOutputCache(
                    key=key,
                    engine=r.engine[:256],
                    output={
                        "text": r.text,
                        "engine": r.engine,
                        "seconds": r.seconds,
                        "meta": r.meta,
                    },
                )
            )
    except Exception as exc:
        logger.warning("model cache write failed", extra={"reason": str(exc)[:200]})


class CachedOCR:
    """OCR engine wrapper with a persistent result cache."""

    def __init__(self, engine: OCREngine, settings: Settings) -> None:
        """Wrap ``engine``."""
        self.engine, self.settings = engine, settings
        self.name = engine.name

    def read(self, image: Image.Image) -> OCRResult:
        """Cached ``engine.read``."""
        key = _key("ocr", self.name, self.settings, "ocr", image_digest(image))
        hit = _get(self.settings, key)
        if hit is not None:
            return hit
        result = self.engine.read(image)
        _put(self.settings, key, result)
        return result


class CachedVision:
    """Vision describer wrapper with a persistent result cache."""

    def __init__(self, describer: Describer, settings: Settings) -> None:
        """Wrap ``describer``."""
        self.describer, self.settings = describer, settings
        self.name = describer.name

    def describe(self, image: Image.Image, language: str, ocr_text: str = "") -> OCRResult:
        """Cached ``describer.describe`` (the OCR text grounds the prompt, so it is keyed)."""
        key = _key(
            "vlm",
            self.name,
            self.settings,
            "vlm",
            image_digest(image),
            language,
            hashlib.sha256(ocr_text.encode()).hexdigest(),
        )
        hit = _get(self.settings, key)
        if hit is not None:
            return hit
        result = self.describer.describe(image, language, ocr_text)
        _put(self.settings, key, result)
        return result
