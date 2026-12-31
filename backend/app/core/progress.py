"""Tells whoever asked how far the answer is (chat stream). Without a listener it does nothing."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

Listener = Callable[[str, dict[str, Any]], None]
_listener: ContextVar[Listener | None] = ContextVar("progress_listener", default=None)


def listen(listener: Listener | None) -> None:
    """Set the listener of the current request (context-local)."""
    _listener.set(listener)


def report(stage: str, **data: Any) -> None:
    """``understanding`` | ``searching`` | ``writing`` | ``part`` (a finished part's text)."""
    f = _listener.get()
    if f is not None:
        f(stage, data)
