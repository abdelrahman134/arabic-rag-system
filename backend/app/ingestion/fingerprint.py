"""Stage fingerprints for incremental (re)ingestion.

A stage's output for one file is valid while its *fingerprint* is unchanged:

    fingerprint(stage) = sha256(file sha256
                                | stage code version
                                | fingerprint(previous stage))

The **code version** of a stage hashes the source files that implement it and the
settings sections it reads (secrets excluded). Editing a parser therefore invalidates
``parse`` and, through the chain, every later stage. Editing ``chunking.py`` re-runs
``chunk`` onward and leaves parse/quality/tables untouched.

Source hashing over-invalidates (a comment edit re-runs the stage). This is deliberate:
a stage is never skipped because someone forgot to bump a version number.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from app.core.settings import Settings

APP = Path(__file__).resolve().parents[1]

# Source files (relative to app/, directories = every .py inside) and settings sections
# each stage depends on. Shared helpers are listed where they change a stage's output.
STAGE_DEPENDENCIES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "parse": (
        (
            "ingestion/parsers",
            "ingestion/model.py",
            "ingestion/convert.py",
            "ingestion/text_encoding.py",
            "ingestion/plausibility.py",
            "ingestion/quality.py",
            "ingestion/stages/parse.py",
        ),
        ("parsing",),
    ),
    "quality": (
        (
            "ingestion/quality.py",
            "ingestion/ocr.py",
            "ingestion/page_layout.py",
            "ingestion/cell_image.py",
            "ingestion/cell_reading.py",
            "ingestion/digit_shapes.py",
            "ingestion/digit_shapes.npz",
            "ingestion/stages/quality.py",
            "ingestion/plausibility.py",
            "core/language.py",
        ),
        ("quality", "ocr", "vlm"),
    ),
    "tables": (("tables", "ingestion/stages/tables.py"), ()),
    "chunk": (
        ("ingestion/chunking.py", "ingestion/stages/indexing.py", "core/arabic.py"),
        ("chunking",),
    ),
    "enrich": (
        (
            "ingestion/enrich.py",
            "ingestion/stages/indexing.py",
            "prompts/enrichment",
            "generation/prompts.py",
        ),
        ("enrich",),
    ),
    "embed": (
        (
            "retrieval/embeddings.py",
            "retrieval/index.py",
            "retrieval/sparse.py",
            "ingestion/stages/indexing.py",
            "core/arabic.py",
        ),
        ("embedding", "qdrant"),
    ),
    "render": (
        ("ingestion/stages/render.py", "ingestion/convert.py", "core/arabic.py"),
        ("render",),
    ),
    "finalize": (("ingestion/stages/finalize.py", "ingestion/stages/indexing.py"), ()),
}


# Production stage order (factory.build_stages must match; a test checks it).
STAGE_ORDER: tuple[str, ...] = tuple(STAGE_DEPENDENCIES)


def _files(rel: str) -> list[Path]:
    p = APP / rel
    if p.is_dir():
        return sorted(x for x in p.rglob("*") if x.suffix in (".py", ".yaml", ".yml"))
    return [p] if p.exists() else []


@lru_cache(maxsize=64)
def source_hash(paths: tuple[str, ...]) -> str:
    """SHA-256 over the given source files/directories (relative to app/)."""
    h = hashlib.sha256()
    for rel in paths:
        for f in _files(rel):
            h.update(str(f.relative_to(APP)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def _plain(value: Any) -> Any:
    if isinstance(value, SecretStr):
        return "<secret>"  # secrets never enter a fingerprint (or a log)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in sorted(value.items())}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, Path):
        return value.name  # model folder name, not the machine-specific path
    return value


#: where a model runs, not what it reads: pages read on the GPU stay valid on the CPU
PLACE_ONLY = frozenset({"device", "dtype", "timeout_s"})


def settings_hash(settings: Settings, sections: tuple[str, ...]) -> str:
    """SHA-256 over settings sections (secrets masked, model paths reduced to names)."""
    data = {
        s: {
            k: v
            for k, v in _plain(dict(getattr(settings, s))).items()
            if s != "ocr" or k not in PLACE_ONLY
        }
        for s in sections
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def code_version(stage: str, settings: Settings) -> str:
    """Hash of a stage's source files and settings sections.

    Stages not listed in STAGE_DEPENDENCIES (test doubles) are versioned by name only.
    """
    if stage not in STAGE_DEPENDENCIES:
        return hashlib.sha256(f"unlisted:{stage}".encode()).hexdigest()
    paths, sections = STAGE_DEPENDENCIES[stage]
    return hashlib.sha256(
        f"{source_hash(paths)}|{settings_hash(settings, sections)}".encode()
    ).hexdigest()


def stage_fingerprints(stages: list[str], file_sha256: str, settings: Settings) -> dict[str, str]:
    """Chained fingerprint of every stage for one file."""
    out: dict[str, str] = {}
    prev = ""
    for name in stages:
        fp = hashlib.sha256(
            f"{file_sha256}|{code_version(name, settings)}|{prev}".encode()
        ).hexdigest()
        out[name] = fp
        prev = fp
    return out


def first_stale(stages: list[str], stored: dict[str, str], current: dict[str, str]) -> int | None:
    """Index of the first stage whose stored fingerprint differs; None if all are current."""
    for i, name in enumerate(stages):
        if stored.get(name) != current[name]:
            return i
    return None
