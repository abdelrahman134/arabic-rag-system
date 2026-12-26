"""Does a parsed meaning ask for the same thing as the expected one?"""

from __future__ import annotations

from typing import Any

from app.understanding.layer import COUNTRIES, DATASETS
from app.understanding.meaning import Meaning
from eval.ssb.synthetic.build_examples import expected, fixture_index


def _value(dataset: str, field: str, v: str) -> str:
    x = v.strip().lower()
    f = DATASETS[dataset].fields.get(field)
    if f is not None:
        for code, labels in f.values.items():
            if x in {code, *(s.lower() for s in labels)}:
                return code
    if field == "flag":
        for code, names in COUNTRIES.items():
            if x in {code.lower(), *(n.lower() for n in names)}:
                return code
    return x


def key(m: Meaning) -> tuple[Any, ...]:
    """Everything that changes the answer, in a comparable form."""
    if m.domain != "vessel_data":
        return (m.domain, m.task if m.domain == "documents" else "")
    index = fixture_index()

    def ident(v: str) -> str:
        hits = index.by_id.get(v) or index.name_matches(v)
        return "|".join(sorted({i.mmsi or i.name or "" for i in hits})) or v.upper()

    ds = m.dataset or "positions"
    filters = tuple(sorted((c.field, c.op, _value(ds, c.field, c.value)) for c in m.filters))
    grouped = m.group_by if m.group_by and not (m.compare and m.group_by == "vessel") else ""
    # top-N wording and "which vessels" list: the order only matters with a limit
    order = (m.order, m.limit) if m.limit else ("", None)
    agg = m.agg if m.metric not in DATASETS[ds].fields or m.agg in ("min", "max", "avg") else ""
    if m.record_id:
        return ("record", m.record_id.lower())
    return (
        m.domain,
        ds,
        m.metric,
        agg,
        tuple(sorted(map(ident, m.vessels))),
        filters,
        m.date_from,
        m.date_to,
        m.last_days,
        grouped,
        order,
    )


def same_meaning(want: dict[str, Any], got: dict[str, Any]) -> bool:
    """``want`` is the ``m:`` shorthand, ``got`` a dumped Meaning."""
    try:
        return key(expected(want)) == key(Meaning.model_validate(got).canonical())
    except ValueError:
        return False
