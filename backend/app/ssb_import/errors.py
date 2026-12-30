"""Failures of an import, as codes that the page translates. Never an address or a password."""

from __future__ import annotations


class ImportFailed(Exception):
    """The delivery is not used; the data in use stays as it was."""

    def __init__(self, code: str, detail: str = "") -> None:
        """``code``: stable and translated by the page; ``detail``: names of tables, columns."""
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


class Cancelled(ImportFailed):
    """Somebody pressed Cancel."""

    def __init__(self) -> None:
        """No detail is needed."""
        super().__init__("cancelled")
