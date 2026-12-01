"""File storage behind an interface (local filesystem implementation).

Keys are '/'-separated relative paths. Layout::

    originals/<sha[:2]>/<sha256><ext>        uploaded files (kept for audit, never rewritten)
    derived/<version_id>/...                 converted files, page images, markdown
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Protocol


class Storage(Protocol):
    """Minimal storage interface; a future S3/MinIO backend implements the same methods."""

    def put_file(self, src: Path, key: str) -> str:
        """Copy a local file to ``key``; return the key."""
        ...

    def put_bytes(self, data: bytes, key: str) -> str:
        """Write bytes to ``key``; return the key."""
        ...

    def local_path(self, key: str) -> Path:
        """A local filesystem path for reading ``key``."""
        ...

    def exists(self, key: str) -> bool:
        """Whether ``key`` exists."""
        ...

    def delete_prefix(self, prefix: str) -> None:
        """Delete every key under ``prefix`` (used to clear derived files on re-processing)."""
        ...

    def delete_original(self, key: str) -> None:
        """Remove an original upload (only when its document is deleted)."""
        ...


class LocalStorage:
    """Storage on a local directory."""

    def __init__(self, root: Path) -> None:
        """Create storage rooted at ``root`` (created if missing)."""
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError(f"key escapes storage root: {key!r}")
        return p

    def put_file(self, src: Path, key: str) -> str:
        """Copy ``src`` into storage (atomic rename)."""
        dst = self._path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".part")
        shutil.copyfile(src, tmp)
        tmp.replace(dst)
        return key

    def put_bytes(self, data: bytes, key: str) -> str:
        """Write bytes (atomic rename)."""
        dst = self._path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(dst)
        return key

    def local_path(self, key: str) -> Path:
        """Filesystem path of ``key``."""
        return self._path(key)

    def exists(self, key: str) -> bool:
        """Whether ``key`` exists."""
        return self._path(key).exists()

    def delete_prefix(self, prefix: str) -> None:
        """Remove a derived-files directory. Refuses to touch originals."""
        if prefix.startswith("originals"):
            raise ValueError("originals are immutable")
        p = self._path(prefix)
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()

    def delete_original(self, key: str) -> None:
        """Remove an original upload (only when its document is deleted)."""
        if not key.startswith("originals/"):
            raise ValueError(f"not an original: {key!r}")
        self._path(key).unlink(missing_ok=True)


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    """Streaming SHA-256 of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


def original_key(sha: str, suffix: str) -> str:
    """Storage key for an uploaded original."""
    return f"originals/{sha[:2]}/{sha}{suffix.lower()}"


def derived_prefix(version_id: object) -> str:
    """Prefix for everything derived from one version."""
    return f"derived/{version_id}"
