"""The permanent store of the SSB tables: immutable Parquet files and one small state file.

    <storage>/ssb_store/
        CURRENT                       the name of the state in use
        states/<state>.json           which files belong to it, and how far each source was read
        data/<table>/<run>-<month>.parquet     typed rows, sorted by ship and time
        data/days/<run>-<month>.parquet        one row per ship and day
        data/earlier/<run>-<table>.parquet     replaced values with the time of their replacement
        archive/<run>/<table>.parquet          what each delivery added or changed: never touched
        rejected/<run>/<table>.parquet         rows put aside, with the reason
        work/<run>/                            unfinished; removed by the next import

A file is never changed after it was written. An import writes new files for the months that
changed and then replaces ``CURRENT`` in one step, so a question sees the old data or the new
data and never a mixture; the previous states stay for an undo.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.understanding.layer import DATASETS

FOLDER = "ssb_store"
KEEP_STATES = 10
EARTH_KM = 6371.0088
#: a silence longer than this is a gap (as in the answers)
GAP_HOURS = 6.0
TYPES = {"text": "VARCHAR", "flag": "VARCHAR", "number": "DOUBLE", "integer": "BIGINT",
         "time": "TIMESTAMP"}  # fmt: skip


def quote(identifier: str) -> str:
    """Quoted SQL identifier."""
    return '"' + identifier.replace('"', '""') + '"'


def columns(dataset: str) -> dict[str, str]:
    """Stored column -> SQL type."""
    fields = {n: TYPES[f.type] for n, f in DATASETS[dataset].fields.items()}
    return fields | {"id": "VARCHAR", "vessel_key": "VARCHAR", "_updated": "TIMESTAMP"}


@dataclass
class TableState:
    """One table in a state."""

    #: month ("2026-12", "none" without a time, "now" for the present state) -> file, rows
    files: dict[str, tuple[str, int]] = field(default_factory=dict)
    #: positions only: month -> file with one row per ship and day
    days: dict[str, str] = field(default_factory=dict)
    earlier: list[str] = field(default_factory=list)
    #: [time of the import, highest cursor value seen], newest last
    marks: list[list[str]] = field(default_factory=list)
    files_done: dict[str, list[float]] = field(default_factory=dict)
    until: str = ""  # newest time in the rows

    @property
    def rows(self) -> int:
        """Rows in use."""
        return sum(n for _, n in self.files.values())


@dataclass
class State:
    """Everything that belongs together at one moment."""

    name: str = ""
    parent: str = ""
    created: str = ""
    run: str = ""
    tables: dict[str, TableState] = field(default_factory=dict)
    #: times in which no ship at all has a report: missing deliveries, not silent ships
    silences: list[list[str]] = field(default_factory=list)

    @property
    def until(self) -> datetime | None:
        """The newest time in the data: "now" for every question."""
        times = {k: datetime.fromisoformat(t.until) for k, t in self.tables.items() if t.until}
        return times.get("positions") or max(times.values(), default=None)

    def paths(self) -> set[str]:
        """All files of the state."""
        out: set[str] = set()
        for t in self.tables.values():
            out |= {p for p, _ in t.files.values()} | set(t.days.values()) | set(t.earlier)
        return out

    def next(self, run: str, now: datetime) -> State:
        """A copy to change."""
        n = int(self.name.split("-")[0]) + 1 if self.name else 1
        new = deepcopy(self)
        new.name, new.parent, new.run = f"{n:06d}-{run[:8]}", self.name, run
        new.created = now.astimezone(UTC).isoformat()
        return new


def _sync(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_file(path: Path, text: str) -> None:
    """Write completely or not at all, also when the power fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    _sync(tmp)
    tmp.replace(path)
    _sync(path.parent)


class History:
    """Reads and publishes states."""

    def __init__(self, storage_root: Path) -> None:
        """``storage_root``: ``STORAGE_ROOT`` of the application."""
        self.root = storage_root.resolve() / FOLDER

    # ------------------------------------------------------------------ reading
    def current_name(self) -> str:
        """Name of the state in use; empty before the first import."""
        try:
            return (self.root / "CURRENT").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return ""

    def load(self, name: str) -> State:
        """A state by name."""
        raw = json.loads((self.root / "states" / f"{name}.json").read_text(encoding="utf-8"))
        tables = {
            k: TableState(**v | {"files": {m: (f[0], f[1]) for m, f in v["files"].items()}})
            for k, v in raw.pop("tables").items()
        }
        return State(**raw, tables=tables)

    def current(self) -> State:
        """The state in use (an empty one before the first import)."""
        name = self.current_name()
        return self.load(name) if name else State()

    def path(self, relative: str) -> str:
        """Absolute path of a file of a state."""
        return (self.root / relative).as_posix()

    def names(self) -> list[str]:
        """All kept states, oldest first."""
        return sorted(p.stem for p in (self.root / "states").glob("*.json"))

    # ---------------------------------------------------------------- publishing
    def publish(self, state: State) -> None:
        """Make ``state`` the one in use. Until the last line nothing has changed."""
        old = self.load(state.parent).paths() if state.parent else set()
        for p in sorted(state.paths() - old):
            _sync(self.root / p)
            _sync((self.root / p).parent)
        body = {**state.__dict__, "tables": {k: t.__dict__ for k, t in state.tables.items()}}
        write_file(self.root / "states" / f"{state.name}.json", json.dumps(body, indent=1))
        write_file(self.root / "CURRENT", state.name)

    def undo(self) -> State:
        """Go back to the state before the present one."""
        parent = self.current().parent
        if not parent or not (self.root / "states" / f"{parent}.json").exists():
            raise LookupError("nothing to undo")
        write_file(self.root / "CURRENT", parent)
        return self.load(parent)

    def tidy(self) -> list[str]:
        """Remove unfinished work and working files that no kept state uses.

        No delivered row is lost: the archive has every row as it was delivered. The states that
        lead back from the present one are kept, newest first.
        """
        shutil.rmtree(self.root / "work", ignore_errors=True)
        chain: list[str] = []
        name = self.current_name()
        while name and len(chain) < KEEP_STATES and name in self.names():
            chain.append(name)
            name = self.load(name).parent
        if not chain:
            return []
        for other in set(self.names()) - set(chain):
            (self.root / "states" / f"{other}.json").unlink()
        used: set[str] = set()
        for name in chain:
            used |= self.load(name).paths()
        gone = []
        for p in (self.root / "data").rglob("*.parquet"):
            rel = p.relative_to(self.root).as_posix()
            if rel not in used:
                p.unlink()
                gone.append(rel)
        return gone

    def expire(self, limit: datetime) -> None:
        """Retention: deliveries and rejected rows that arrived before ``limit``."""
        for kind in ("archive", "rejected"):
            for p in (self.root / kind).rglob("*.parquet"):
                if p.stat().st_mtime < limit.timestamp():
                    p.unlink()

    def size(self) -> int:
        """Bytes on the disk."""
        return sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())


def sources(paths: Iterable[str]) -> str:
    """``read_parquet`` over the files, as SQL text (the paths come from a state file)."""
    items = ", ".join("'" + p.replace("'", "''") + "'" for p in paths)
    return f"read_parquet([{items}], union_by_name=true)"


__all__ = ["GAP_HOURS", "History", "State", "TableState", "columns", "quote", "sources"]
