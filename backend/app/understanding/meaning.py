"""The structured meaning of a question: the only thing the LLM may produce."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.understanding.layer import ADDITIVE, DATASETS, METRICS
from app.understanding.register import REGISTER
from app.understanding.relations import RELATION_FIELDS, RELATIONS

Domain = Literal["vessel_data", "documents", "library", "chitchat"]
Agg = Literal["count", "min", "max", "avg", "median", "sum", "range", "list", "value", "different"]
Op = Literal["=", "!=", ">", ">=", "<", "<="]
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FILTER_FIELDS = sorted(
    {f for d in DATASETS.values() for f in d.fields} | {"gap_hours", "id", *RELATION_FIELDS}
)
GROUPS = [
    "vessel",
    "day",
    "month",
    *sorted(
        {
            "kind",
            "severity",
            "class",
            "flag",
            "navy",
            "place",
            "ship",
            "ship_type",
            "destination",
            "vessel_type",
            "theater",
            "confidence",
            "status",
        }
    ),
]
METRIC_NAMES = (
    sorted(METRICS)
    + list(REGISTER)
    + sorted({f for d in DATASETS.values() for f in d.fields} - set(METRICS))
)


#: Tables in which a row is a vessel, so counting rows counts vessels.
ONE_ROW_PER_VESSEL = ("tracked",)
#: Tables in which one row is one ship: a list of them is a list of names.
SHIP_LISTS = ("tracked", "contacts", "military")


class Condition(BaseModel):
    """One constraint of the question."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    field: str
    op: Op = "="
    value: str
    #: the words of the question that state it
    said: str = Field(default="", alias="from")
    #: taken over from the previous question, not from this one
    inherited: bool = False

    @field_validator("value", mode="before")
    @classmethod
    def _text(cls, v: Any) -> str:
        return {True: "yes", False: "no"}.get(v, str(v)) if isinstance(v, bool) else str(v)


class Having(BaseModel):
    """A condition on the counted result: "seen at least 10 times"."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    op: Literal[">", ">=", "<", "<=", "="] = ">="
    value: float
    said: str = Field(default="", alias="from")


class Meaning(BaseModel):
    """What is asked, over which data, for whom, when, under which constraints."""

    model_config = ConfigDict(extra="ignore")

    domain: Domain
    task: Literal["fact", "list", "summary", "compare", "table"] = "fact"
    #: documents: the version in force, the one before it, or all (what changed, or a version
    #: named by its number, which can be the current one)
    version: Literal["latest", "earlier", "all"] = "latest"
    dataset: str | None = None
    metric: str | None = None
    agg: Agg | None = None
    vessels: list[str] = Field(default_factory=list, max_length=10)
    filters: list[Condition] = Field(default_factory=list, max_length=8)
    date_from: str | None = None
    date_to: str | None = None
    last_days: int | None = Field(default=None, ge=1, le=3660)
    #: set by code only: "last 24 hours", and the word ("today") the dates were worked out from
    hours: int | None = Field(default=None, ge=1, le=100000)
    clock: str = ""
    group_by: str | None = None
    order: Literal["asc", "desc"] | None = None
    limit: int | None = Field(default=None, ge=1, le=1000)
    having: Having | None = None
    compare: bool = False
    record_id: str | None = None
    page: int | None = Field(default=None, ge=1, le=10000)
    #: [lat, lon] or [lat, lon, lat, lon]; read from the text by code, never by the LLM
    area: list[float] = Field(default_factory=list, max_length=4)
    confidence: Literal["high", "low"] = "high"
    #: "vessel" when the question points to a vessel ("its speed") that nothing names
    missing_info: str | None = None
    #: the words that name an asked fact which no table holds ("captain"): nothing else is answered
    not_stored: str = Field(default="", max_length=120)
    #: a question that asks two or three different things: each as a question of its own
    parts: list[str] = Field(default_factory=list, max_length=3)

    @field_validator("limit", mode="before")
    @classmethod
    def _limit(cls, v: Any) -> Any:
        """Small models sometimes write "all" as a huge number (or 0)."""
        return None if isinstance(v, int) and not 1 <= v <= 1000 else v

    @field_validator("dataset")
    @classmethod
    def _dataset(cls, v: str | None) -> str | None:
        if v is not None and v not in DATASETS:
            raise ValueError(f"unknown dataset {v}")
        return v

    @field_validator("date_from", "date_to")
    @classmethod
    def _date(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        v = re.sub(r"(?<=^\d{4}-\d\d-\d\d)[T ][\d:.]+Z?$", "", v or "")  # a clock time after it
        if not _DATE.match(v or ""):
            raise ValueError("dates are YYYY-MM-DD")
        return v

    @field_validator("group_by")
    @classmethod
    def _group(cls, v: str | None) -> str | None:
        return None if v in (None, "", "none") else v

    def canonical(self) -> Meaning:
        """Equivalent spellings of one meaning become identical."""
        m = self.model_copy(deep=True)
        m.parts = [p.strip() for p in m.parts if p.strip()]
        if len(m.parts) > 1:  # each part is understood on its own
            return Meaning(domain=m.domain, parts=m.parts, confidence=m.confidence)
        m.parts = []
        if m.not_stored and m.domain == "vessel_data":
            return Meaning(domain=m.domain, vessels=m.vessels, not_stored=m.not_stored.strip())
        if m.domain != "vessel_data":
            return Meaning(
                domain=m.domain,
                task=m.task,
                version=m.version if m.domain == "documents" else "latest",
                confidence=m.confidence,
            )
        tracked = DATASETS["tracked"].fields
        if (
            m.metric == "unique_vessels"
            and m.filters
            and all(c.field in tracked for c in m.filters)
        ):
            m.dataset, m.metric, m.agg = "tracked", "records", "count"  # "how many of this type"
        if m.metric in ("list_names", "all_vessels") and (m.filters or m.date_from or m.date_to):
            m.metric, m.agg, m.group_by = "records", "count", "vessel"  # which ships, not all
        if m.metric in REGISTER:
            return Meaning(
                domain=m.domain,
                metric=m.metric,
                vessels=m.vessels,
                page=m.page,
                filters=m.filters,
                date_from=m.date_from,
                date_to=m.date_to,
                confidence=m.confidence,
                missing_info=m.missing_info,
            )
        m.page = None
        ds = m.dataset or "positions"
        m.dataset = ds
        # A date column of the table and "time" are the same thing for the table's own clock.
        if m.metric in (None, "", "count"):
            m.metric = "records"
        if m.record_id and not m.vessels and m.metric != "nearby":
            m.metric, m.agg = "details", None
        if m.metric == "active_days" and m.group_by == "day":
            m.metric = "records"  # days counted per day are always 1: activity per day is meant
        if m.metric == "records" and m.agg == "different" and m.group_by in DATASETS[ds].fields:
            m.metric, m.group_by = m.group_by, None  # rows never differ: "different destinations"
        if m.metric in ("records", "vessels", "active_days") and m.agg not in ("list",):
            m.agg = "count"
        if m.metric == "distance":
            m.agg = "sum"
        if m.metric == "vessels" and m.group_by in ("vessel", "ship", "name", "mmsi"):
            m.group_by = None  # different ships per ship are always 1
        if (
            m.metric in ("records", "name")
            and m.agg == "list"
            and ds in SHIP_LISTS
            and not m.vessels
        ):
            m.metric, m.agg, m.group_by = "records", "count", m.group_by or "vessel"  # the ships
        same = [c for c in m.filters if c.field == m.group_by]
        if m.agg in ("sum", "avg", "median") and (
            (m.group_by == "vessel" and ds in ("tracked", "contacts"))
            or (len(same) == 1 and same[0].op == "=")
        ):
            m.group_by = m.order = m.limit = None  # a total of single values is one number
        if m.agg == "different":  # different ships and days have a metric of their own
            if m.group_by in DATASETS[ds].fields and m.metric not in GROUPS:
                m.metric, m.group_by = m.group_by, None  # "how many different places"
            clock = DATASETS[ds].fields.get(m.metric or "")
            if m.metric in ("records", "vessels", "mmsi", "imo", "name", "ship", "details"):
                m.metric, m.agg = "vessels", "count"
            elif m.metric in ("time", "active_days", "position") or (
                clock and clock.type == "time"
            ):
                m.metric, m.agg = "active_days", "count"
            elif m.group_by == m.metric:  # "ships by flag"; a check follows for "how many flags"
                m.metric, m.agg = "records", "count"
            m.order = m.limit = None
        measured = DATASETS[ds].fields.get(m.metric or "")
        if not measured or measured.type not in ("number", "integer"):
            pass
        elif m.agg == "count" and not m.vessels:
            m.metric = "records"  # "how many were built in 2010" counts ships, not years
        elif m.agg == "count" or (m.agg == "sum" and m.metric not in ADDITIVE):
            m.agg = None  # the number of readings is not a speed, and speeds do not add up
        if m.metric in ("details", "movement", *RELATIONS):
            m.agg = None
        if m.metric == "gap" and m.agg in (None, "value"):
            m.agg = "list"
        if m.metric == "gap" and m.agg == "range":
            m.agg = "max"
        if m.metric == "position":
            m.agg = "min" if m.agg == "min" else "max"
        if m.metric in RELATIONS:
            m.group_by = m.order = None
            return m
        # ---- equivalent spellings of one meaning
        columns = DATASETS[ds].fields
        for a, b in (("ship_type", "vessel_type"), ("vessel_type", "ship_type")):
            if a not in columns and b in columns:  # one column, named differently per table
                for c in m.filters:
                    c.field = b if c.field == a else c.field
                m.group_by = b if m.group_by == a else m.group_by
        said: dict[str, set[str]] = {}
        for c in m.filters:
            if c.op == "=":
                said.setdefault(c.field, set()).add(c.value.strip().lower())
        several = [f for f, v in said.items() if len(v) > 1 and f in GROUPS]
        if len(several) == 1 and m.agg == "count" and not (m.group_by or len(m.vessels) > 1):
            m.group_by = several[0]  # no row has two severities: each of them is meant
        if ds in ONE_ROW_PER_VESSEL and m.metric == "vessels":
            m.metric = "records"
        if m.metric == "gap":  # every gap is longer than nothing
            m.filters = [
                c for c in m.filters if not (c.field == "gap_hours" and c.value in ("0", "0.0"))
            ]
        if (
            m.agg in ("min", "max")
            and measured
            and measured.type in ("number", "integer")
            and ds in ("positions", "tracked")
            and not (m.vessels or m.group_by or m.record_id or m.missing_info)
        ):
            m.group_by = "vessel"  # the highest value of all vessels is told with its vessel
        if m.vessels and m.group_by == "vessel":
            m.group_by = m.order = m.limit = None  # the named vessels are the grouping
        if m.group_by == "month" and m.date_from and (m.date_from[:7] == (m.date_to or "")[:7]):
            m.group_by = m.limit = None  # one month is one number
        if m.group_by == "vessel" or m.metric == "vessels":
            m.missing_info = None  # "which vessel ...?" asks for a vessel, it does not lack one
        if len(m.vessels) > 1 and not m.group_by:
            m.compare = True
            if m.agg != "list":  # every named vessel is shown, not only the first of them
                m.order = m.limit = None
        if m.compare and len(m.vessels) < 2:
            m.compare = False
        if m.having and not m.group_by:
            m.group_by = None if m.vessels else "vessel"
            m.having = m.having if m.group_by else None
        if m.having and m.agg == "count":  # "the heaviest ship" keeps its one
            m.limit = None if m.limit in (1, int(m.having.value)) else m.limit
        if m.group_by in ("day", "month") and not m.limit:
            m.order = None  # a calendar, unless the busiest days are asked for
        if m.agg in ("min", "max") and m.group_by == "vessel" and not m.vessels and not m.order:
            m.order, m.limit = ("asc" if m.agg == "min" else "desc"), m.limit or 1
        return m


def json_schema() -> dict[str, Any]:
    """Schema for constrained decoding: small, flat, enums wherever possible."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "domain": {
                "type": "string",
                "enum": ["vessel_data", "documents", "library", "chitchat"],
            },
            "parts": {"type": "array", "maxItems": 3, "items": {"type": "string"}},
            "not_stored": {"type": "string", "maxLength": 60},
            "task": {"type": "string", "enum": ["fact", "list", "summary", "compare", "table"]},
            "version": {"type": "string", "enum": ["earlier", "all"]},
            "dataset": {"type": "string", "enum": list(DATASETS)},
            "metric": {"type": "string", "enum": METRIC_NAMES},
            "agg": {
                "type": "string",
                "enum": [
                    "count",
                    "min",
                    "max",
                    "avg",
                    "median",
                    "sum",
                    "range",
                    "list",
                    "value",
                    "different",
                ],
            },
            "vessels": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
            "filters": {
                "type": "array",
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "from": {"type": "string", "maxLength": 80},
                        "field": {"type": "string", "enum": FILTER_FIELDS},
                        "op": {"type": "string", "enum": ["=", "!=", ">", ">=", "<", "<="]},
                        "value": {"type": "string"},
                    },
                    "required": ["from", "field", "op", "value"],
                },
            },
            "date_from": {"type": "string"},
            "date_to": {"type": "string"},
            "last_days": {"type": "integer"},
            "group_by": {"type": "string", "enum": GROUPS},
            "order": {"type": "string", "enum": ["asc", "desc"]},
            "limit": {"type": "integer"},
            "having": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "from": {"type": "string", "maxLength": 60},
                    "op": {"type": "string", "enum": [">", ">=", "<", "<=", "="]},
                    "value": {"type": "number"},
                },
                "required": ["from", "op", "value"],
            },
            "record_id": {"type": "string"},
            "page": {"type": "integer"},
            "confidence": {"type": "string", "enum": ["high", "low"]},
            "missing_info": {"type": "string", "enum": ["vessel"]},
        },
        "required": ["domain"],
    }
