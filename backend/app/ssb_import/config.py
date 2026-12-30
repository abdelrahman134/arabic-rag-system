"""What to fetch and how its columns are called: one YAML file, no code (``SSB_IMPORT_CONFIG``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.ssb_import.errors import ImportFailed
from app.understanding.layer import DATASETS

#: Tables whose rows are added. The others hold the present state of each ship.
ADDED = ("positions", "events", "sightings")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Paging(_Strict):
    """How an HTTP source splits a long answer."""

    kind: Literal["none", "page", "offset", "next"] = "none"
    param: str = "page"  # page number, offset, or the marker that "next" gave
    size_param: str = ""
    size: int = Field(default=5000, gt=0)
    first: int = 1  # number of the first page
    next: str = "next"  # path in the answer to the marker or link of the next page


class Http(_Strict):
    """One HTTP API; its address and password are in ``.env``."""

    auth: Literal["none", "basic", "bearer", "header"] = "none"
    auth_header: str = "X-Api-Key"
    rows: str = ""  # path to the list in the answer ("data.items"); empty: the answer is the list
    paging: Paging = Paging()


class Source(_Strict):
    """Where the data comes from."""

    type: Literal["http", "database", "folder"]
    http: Http = Http()
    timeout_s: float = Field(default=60, gt=0)
    retries: int = Field(default=3, ge=0)
    #: files changed within the last seconds are still being written
    settle_s: float = Field(default=60, ge=0)


class Cursor(_Strict):
    """The column that tells which rows are new."""

    column: str
    kind: Literal["time", "id"]
    param: str = ""  # HTTP: the query parameter that takes "from here on"


class Table(_Strict):
    """One table of the source."""

    #: HTTP path, SQL table (or SELECT), or file pattern
    source: str
    #: new: only new rows arrive; full: every delivery is a complete copy. Never guessed.
    delivery: Literal["new", "full"]
    #: rows that a complete copy no longer has: keep them, or close them (kept as earlier values)
    when_missing: Literal["keep", "close"] | None = None
    cursor: Cursor | None = None
    id: str = ""  # record ID; without one a row is found by ship and time
    updated: str = ""  # "last updated" column: the newer version of a record wins
    columns: dict[str, str]  # our name -> name in the source

    @model_validator(mode="after")
    def _said(self) -> Table:
        if self.delivery == "full" and self.when_missing is None:
            raise ValueError("a full copy needs when_missing: keep or close")
        return self


class ImportConfig(_Strict):
    """The whole file."""

    source: Source
    #: time zone of times without one; must be given, never guessed
    time_zone: str
    times: Literal["iso", "epoch_s", "epoch_ms"] = "iso"
    overlap_hours: float = Field(default=24, ge=0)
    max_bad_share: float = Field(default=0.05, ge=0, le=1)
    #: a full copy with less than this share of the rows in use is not believed
    min_full_share: float = Field(default=0.5, ge=0, le=1)
    tables: dict[str, Table]

    @model_validator(mode="after")
    def _known(self) -> ImportConfig:
        ZoneInfo(self.time_zone)
        for name, t in self.tables.items():
            if name not in DATASETS:
                raise ValueError(f"unknown table {name}")
            unknown = set(t.columns) - set(DATASETS[name].fields)
            if unknown:
                raise ValueError(f"{name}: unknown columns {sorted(unknown)}")
            if self.source.type != "folder" and t.delivery == "new" and t.cursor is None:
                raise ValueError(f"{name}: delivery 'new' needs a cursor")
            if not t.id and not set(identity(name)) <= set(t.columns):
                raise ValueError(f"{name}: needs an id or the columns {identity(name)}")
        return self


def identity(dataset: str) -> list[str]:
    """The columns that identify a row that has no record ID."""
    d = DATASETS[dataset]
    who = d.vessel_name if d.vessel_id is None else "mmsi"
    return [str(who), str(d.time)] if dataset in ADDED else [str(who)]


def load(path: Path) -> ImportConfig:
    """The checked configuration."""
    if not path.exists():
        raise ImportFailed("not_configured")
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        return ImportConfig.model_validate(raw)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(x) for x in first["loc"])
        raise ImportFailed("config_wrong", f"{where} {first['msg']}".strip()) from e
    except (yaml.YAMLError, KeyError, ValueError) as e:
        raise ImportFailed("config_wrong", type(e).__name__) from e
