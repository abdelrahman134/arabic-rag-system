"""LibreOffice headless conversion (batch) with an isolated user profile. Dev-only."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from eval.generate_corpus.context import FAMILY_AR, FONTS_DIR


def soffice() -> str:
    """Path of the soffice binary."""
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        raise RuntimeError("LibreOffice (soffice) is required to generate the corpus")
    return exe


def ensure_fonts() -> None:
    """Make the vendored fonts visible to LibreOffice (user font dir) if not installed."""
    listed = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True).stdout
    if FAMILY_AR in listed:
        return
    target = Path.home() / ".local" / "share" / "fonts" / "rag-corpus"
    target.mkdir(parents=True, exist_ok=True)
    for f in FONTS_DIR.glob("*.ttf"):
        shutil.copy2(f, target / f.name)
    subprocess.run(["fc-cache", "-f", str(target)], check=True, capture_output=True)


def convert(files: list[Path], target: str, outdir: Path, timeout: int = 300) -> list[Path]:
    """Convert ``files`` with LibreOffice in one batch.

    Args:
        files: Input documents.
        target: ``--convert-to`` argument, e.g. ``"pdf"`` or ``"doc:MS Word 97"``.
        outdir: Output directory.

    Returns:
        Output paths (same stems, new extension). Raises if any is missing.
    """
    if not files:
        return []
    outdir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lo-profile-") as profile:
        cmd = [
            soffice(),
            f"-env:UserInstallation=file://{profile}",
            "--headless",
            "--norestore",
            "--convert-to",
            target,
            "--outdir",
            str(outdir),
            *map(str, files),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    ext = target.split(":", 1)[0]
    outs = [outdir / f"{f.stem}.{ext}" for f in files]
    missing = [o for o in outs if not o.exists()]
    if missing:
        raise RuntimeError(f"LibreOffice failed for {missing}: {proc.stderr[-2000:]}")
    return outs
