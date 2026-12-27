"""The maintenance note: while scanned pages use the GPU, the chat says so instead of failing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FILE = "maintenance.json"


def state(root: Path) -> dict[str, Any] | None:
    """The note, or None in normal chat mode. An unreadable note still means maintenance."""
    p = root / FILE
    if not p.exists():
        return None
    try:
        return dict(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return {}


def start(root: Path, reason: str, since: str) -> None:
    """Chat answers with the maintenance message from now on."""
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"{FILE}.tmp"
    tmp.write_text(json.dumps({"reason": reason, "since": since}), encoding="utf-8")
    tmp.replace(root / FILE)


def stop(root: Path) -> None:
    """Chat works again."""
    (root / FILE).unlink(missing_ok=True)
