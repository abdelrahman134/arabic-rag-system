"""Build context shared by all builders: output paths, RNG, and the manifest registry."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from app.evaluation.dataset import SourceRef
from eval.generate_corpus.facts import ALL_ROLES, FACTS, OrgData
from eval.generate_corpus.manifest import FileEntry, Manifest, Placement, PlacementCheck
from eval.generate_corpus.truth import TruthRecorder

GENERATOR_VERSION = "1.0.0"
FONTS_DIR = Path(__file__).resolve().parent / "fonts"
FONT_AR = FONTS_DIR / "NotoNaskhArabic-Regular.ttf"
FONT_AR_BOLD = FONTS_DIR / "NotoNaskhArabic-Bold.ttf"
FONT_AR_SANS = FONTS_DIR / "NotoSansArabic-Regular.ttf"
# Image rendering: Amiri covers Arabic AND Latin/symbols (Noto Naskh has no Latin glyphs).
FONT_IMG_AR = FONTS_DIR / "Amiri-Regular.ttf"
FONT_IMG_AR_BOLD = FONTS_DIR / "Amiri-Bold.ttf"
FONT_LATIN = FONTS_DIR / "NotoSans-Regular.ttf"
FONT_LATIN_BOLD = FONTS_DIR / "NotoSans-Bold.ttf"
FAMILY_AR = "Noto Naskh Arabic"
FAMILY_LATIN = "Noto Sans"


class Corpus:
    """Mutable state of one generation run."""

    def __init__(self, out: Path, seed: int, data: OrgData) -> None:
        """Create a context writing into ``out``."""
        self.out = out
        self.seed = seed
        self.data = data
        self.rng = random.Random(f"{seed}:render")
        self.truth = TruthRecorder()
        self.manifest = Manifest(
            generator_version=GENERATOR_VERSION,
            seed=seed,
            roles=list(ALL_ROLES),
            facts=dict(FACTS),
            computed=dict(data.computed),
        )

    def drawn(self, path: str, img: object, **locator: Any) -> None:
        """Record the exact text drawn into ``img`` as ground truth of unit ``locator``."""
        text = img.info["drawn_text"]  # type: ignore[attr-defined]
        self.truth.pixel_text(path, text, **locator)

    def path(self, rel: str) -> Path:
        """Absolute output path for a corpus-relative path (parents created)."""
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def add(self, path: str, **fields: Any) -> FileEntry:
        """Register a generated file in the manifest."""
        if any(f.path == path for f in self.manifest.files):
            raise ValueError(f"duplicate file {path}")
        fields.setdefault("format", Path(path).suffix.lstrip(".").lower())
        fields.setdefault("document_key", Path(path).stem)
        entry = FileEntry(path=path, **fields)
        self.manifest.files.append(entry)
        return entry

    def place(
        self,
        entry: FileEntry,
        fact_id: str,
        evidence: str,
        *,
        check: PlacementCheck = "text",
        part: str = "body",
        **locator: Any,
    ) -> None:
        """Record that ``fact_id`` appears in ``entry`` at ``locator`` as ``evidence``.

        ``locator`` holds SourceRef fields: page / slide / sheet / section / line_start+line_end.
        """
        if fact_id not in FACTS:
            raise KeyError(f"unregistered fact {fact_id}")
        entry.placements.append(
            Placement(
                fact_id=fact_id,
                ref=SourceRef(file=entry.path, **locator),
                evidence=evidence,
                check=check,
                part=part,  # type: ignore[arg-type]
            )
        )
