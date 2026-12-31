"""Vessel identities: what one stored row says about a vessel, and how it is normalised."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

#: Structured table document -> dataset name used in the inventory.
TABLE_DATASETS: dict[str, str] = {
    "ssb:table:fixes": "fixes",
    "ssb:table:tracked-vessels": "tracked-vessels",
    "ssb:table:vessel-events": "vessel-events",
    "ssb:table:ship-sightings": "ship-sightings",
    "ssb:table:ais-contacts": "ais-contacts",
    "ssb:table:area-contacts": "area-contacts",
    "ssb:table:screening-state": "screening-state",
    "ssb:table:map-events": "map-events",
}

#: Column aliases (lower-case) per concept. Actual schemas, not assumptions.
_COL_MMSI = ("mmsi",)
_COL_IMO = ("imo",)
_COL_NAME = ("name", "ship", "vessel_name")
_COL_CALLSIGN = ("callsign",)
_COL_KEY = ("vessel_key", "key")
_COL_TIME = (
    "at",
    "occurred_at",
    "position_at",
    "seen",
    "last_observed_at",
    "first_observed_at",
    "updated_at",
    "posted_at",
    "last_seen_at",
    "first_seen",
    "seen_at",
    "recorded_at",
)
_COL_ID = ("id",)
_COL_HULL = ("hull",)

_MMSI_RE = re.compile(r"^\d{9}$")
_IMO_RE = re.compile(r"^\d{7}$")


# --------------------------------------------------------------------------- model
@dataclass(frozen=True)
class Identifier:
    """One identifier value, original and normalized, with its validation."""

    kind: str  # "mmsi" | "imo"
    original: str
    normalized: str
    valid: bool
    reason: str = ""


@dataclass
class Observation:
    """One source record that carries vessel information."""

    dataset: str
    record_id: str
    document_key: str
    file_name: str
    sheet: str
    table: str
    name_original: str | None = None
    name_normalized: str | None = None
    mmsi: Identifier | None = None
    imo: Identifier | None = None
    callsign: str | None = None
    hull: str | None = None
    observed_at: datetime | None = None
    #: AIS reports of one ship are one observation: how many, and the time of the first one
    n: int = 1
    first_at: datetime | None = None
    identity_id: str | None = None
    classification: str = "UNRESOLVED"
    flags: list[str] = field(default_factory=list)

    def ids(self) -> list[Identifier]:
        return [i for i in (self.mmsi, self.imo) if i is not None]


@dataclass
class Identity:
    """A candidate vessel built only from shared valid identifiers."""

    inventory_id: str
    mmsi: set[str] = field(default_factory=set)
    imo: set[str] = field(default_factory=set)
    names: Counter[str] = field(default_factory=Counter)
    original_names: dict[str, str] = field(default_factory=dict)
    callsigns: set[str] = field(default_factory=set)
    datasets: set[str] = field(default_factory=set)
    observations: list[str] = field(default_factory=list)
    #: dataset -> number of records
    records: Counter[str] = field(default_factory=Counter)
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    status: str = "CONFIRMED_IDENTIFIER"

    def summary(self) -> dict[str, Any]:
        return {
            "inventory_id": self.inventory_id,
            "mmsi": sorted(self.mmsi),
            "imo": sorted(self.imo),
            "names": [self.original_names.get(n, n) for n in self.names],
            "datasets": sorted(self.datasets),
            "observations": self.records.total(),
            "first_seen": str(self.first_seen) if self.first_seen else None,
            "last_seen": str(self.last_seen) if self.last_seen else None,
            "status": self.status,
        }


@dataclass
class Inventory:
    """The complete deterministic result for one permission set."""

    observations: list[Observation] = field(default_factory=list)
    identities: dict[str, Identity] = field(default_factory=dict)
    name_index: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    name_originals: dict[str, str] = field(default_factory=dict)
    records_examined: int = 0
    rows_without_vessel_fields: int = 0
    datasets_seen: dict[str, int] = field(default_factory=dict)
    mmsi_values: dict[str, Identifier] = field(default_factory=dict)
    imo_values: dict[str, Identifier] = field(default_factory=dict)
    mmsi_rows: Counter[str] = field(default_factory=Counter)
    imo_rows: Counter[str] = field(default_factory=Counter)
    source_meta: dict[str, dict[str, str]] = field(default_factory=dict)

    # -------------------------------------------------------------- statistics
    def stats(self) -> dict[str, Any]:
        classes: Counter[str] = Counter()
        for o in self.observations:
            classes[o.classification] += o.n
        valid_mmsi = sorted(k for k, v in self.mmsi_values.items() if v.valid)
        invalid_mmsi = sorted(k for k, v in self.mmsi_values.items() if not v.valid)
        valid_imo = sorted(k for k, v in self.imo_values.items() if v.valid)
        invalid_imo = sorted(k for k, v in self.imo_values.items() if not v.valid)
        conflicts = [i for i in self.identities.values() if i.status == "IDENTITY_CONFLICT"]
        confirmed = [i for i in self.identities.values() if i.status == "CONFIRMED_IDENTIFIER"]
        ambiguous = {n: sorted(v) for n, v in self.name_index.items() if len(v) > 1}
        return {
            "datasets_examined": len(self.datasets_seen),
            "dataset_rows": dict(sorted(self.datasets_seen.items())),
            "records_examined": self.records_examined,
            "rows_without_vessel_fields": self.rows_without_vessel_fields,
            "distinct_vessel_names": len(self.name_index),
            "mmsi": {
                "distinct": len(self.mmsi_values),
                "valid": len(valid_mmsi),
                "invalid": len(invalid_mmsi),
                "invalid_values": [
                    {
                        "value": v,
                        "original": self.mmsi_values[v].original,
                        "reason": self.mmsi_values[v].reason,
                    }
                    for v in invalid_mmsi
                ],
            },
            "imo": {
                "distinct": len(self.imo_values),
                "valid": len(valid_imo),
                "invalid": len(invalid_imo),
                "invalid_values": [
                    {
                        "value": v,
                        "original": self.imo_values[v].original,
                        "reason": self.imo_values[v].reason,
                    }
                    for v in invalid_imo
                ],
            },
            "identities": {
                "confirmed": len(confirmed),
                "conflicts": len(conflicts),
                "total_components": len(self.identities),
            },
            "observation_classes": dict(sorted(classes.items())),
            "name_only_rows": classes.get("NAME_ONLY_MENTION", 0),
            "possible_match_rows": classes.get("POSSIBLE_MATCH", 0),
            "invalid_identifier_rows": classes.get("INVALID_IDENTIFIER", 0),
            "unresolved_rows": classes.get("UNRESOLVED", 0),
            "ambiguous_names": len(ambiguous),
            "identities_in_multiple_datasets": sum(
                1 for i in self.identities.values() if len(i.datasets) > 1
            ),
        }


class UnionFind:
    """Deterministic union-find over identifier nodes."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # keep the lexicographically smaller root: stable inventory ids
            if rb < ra:
                ra, rb = rb, ra
            self.parent[rb] = ra

    def groups(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for x in list(self.parent):
            out[self.find(x)].add(x)
        return dict(out)


# --------------------------------------------------------------------- normalize
def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


_DIGIT_TRANS = str.maketrans(
    {
        **{chr(0x0660 + i): str(i) for i in range(10)},  # Arabic-Indic
        **{chr(0x06F0 + i): str(i) for i in range(10)},  # Persian / Urdu
    }
)


def western_digits(text: Any) -> str:
    """Arabic-Indic and Persian digits -> ASCII digits (other characters kept)."""
    return _text(text).translate(_DIGIT_TRANS)


def _digits(value: Any) -> tuple[str, str]:
    original = _text(value)
    if not original:
        return original, ""
    if isinstance(value, bool):
        return original, ""
    translated = original.translate(_DIGIT_TRANS)
    if isinstance(value, (int, float)) or re.fullmatch(r"-?\d+(?:\.0+)?", translated):
        return original, translated if translated.isdigit() else ""
    return original, "".join(ch for ch in translated if ch.isdigit())


def normalize_mmsi(value: Any) -> Identifier | None:
    """MMSI as text (leading zeros preserved); valid = exactly 9 digits."""
    if value is None or _text(value) == "":
        return None
    original, digits = _digits(value)
    if not digits:
        return Identifier("mmsi", original, "", False, "no_digits")
    if not _MMSI_RE.match(digits):
        return Identifier("mmsi", original, digits, False, f"{len(digits)}_digits")
    return Identifier("mmsi", original, digits, True)


def imo_check_digit(value: str) -> bool:
    """Standard IMO check digit: d7 = (d1*7 + d2*6 + ... + d6*2) mod 10."""
    if not _IMO_RE.match(value):
        return False
    d = [int(c) for c in value]
    return d[6] == sum(d[i] * (7 - i) for i in range(6)) % 10


def normalize_imo(value: Any) -> Identifier | None:
    """IMO as text; valid = 7 digits and a correct check digit."""
    if value is None or _text(value) == "":
        return None
    original, digits = _digits(value)
    if not digits:
        return Identifier("imo", original, "", False, "no_digits")
    if not _IMO_RE.match(digits):
        return Identifier("imo", original, digits, False, f"{len(digits)}_digits")
    if not imo_check_digit(digits):
        return Identifier("imo", original, digits, False, "bad_check_digit")
    return Identifier("imo", original, digits, True)


def normalize_name(value: Any) -> tuple[str | None, str | None]:
    """(original, normalized search form). NFKC + casefold + whitespace only."""
    if value is None:
        return None, None
    original = str(value).strip()
    if not original:
        return None, None
    normalized = unicodedata.normalize("NFKC", original)
    normalized = " ".join(normalized.split()).casefold()
    return original, normalized or None


def normalize_callsign(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    return re.sub(r"[\s\-]+", "", text).upper() or None


def parse_vessel_key(value: Any) -> tuple[str, str] | None:
    """``mmsi:636018325`` / ``imo:9162643`` -> (kind, value)."""
    text = _text(value).lower()
    for prefix in ("mmsi:", "imo:"):
        if text.startswith(prefix):
            return prefix[:-1], text[len(prefix) :].strip()
    return None
