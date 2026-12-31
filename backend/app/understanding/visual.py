"""What the chat draws beside a vessel answer: a small table, speed over time, gaps, a track.

Built from the same read-only store as the answer, so it holds nothing the user may not see.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.understanding.execute import (
    DEFAULT_GAP_HOURS,
    POSITION_METRICS,
    Outcome,
    _Query,
    names_only,
)
from app.understanding.layer import DATASETS
from app.understanding.store import Store

MAX_ROWS = 50
MAX_POINTS = 400

_LABELS = {
    "vessel": ("Vessel", "السفينة"),
    "mmsi": ("MMSI", "رقم MMSI"),
    "from": ("From", "من"),
    "to": ("To", "إلى"),
    "first": ("First", "الأول"),
    "last": ("Last", "الأخير"),
    "records": ("Records", "السجلات"),
    "value": ("Value", "القيمة"),
    "day": ("Day", "اليوم"),
    "month": ("Month", "الشهر"),
    "gap_hours": ("Gap (hours)", "الانقطاع (ساعة)"),
    "longest": ("Longest gap (hours)", "أطول انقطاع (ساعة)"),
    "distance": ("Distance (km)", "المسافة (كم)"),
    "active_days": ("Active days", "أيام الظهور"),
    "latest": ("Latest speed (knots)", "آخر سرعة (عقدة)"),
    "avg": ("Average speed (knots)", "متوسط السرعة (عقدة)"),
    "max": ("Highest speed (knots)", "أعلى سرعة (عقدة)"),
    "n": ("Readings", "القراءات"),
}
#: what "value" means for a metric that is no column of the table
_VALUE = {
    "records": ("Records", "السجلات"),
    "vessels": ("Vessels", "السفن"),
    "distance": ("Distance (km)", "المسافة (كم)"),
    "active_days": ("Active days", "أيام الظهور"),
    "speed": ("Speed (knots)", "السرعة (عقدة)"),
}


def _cell(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, float):
        return round(v, 4 if abs(v) < 1 else 2)
    return v if isinstance(v, int | str) or v is None else str(v)


def table(out: Outcome, store: Store, lang: str) -> dict[str, Any] | None:
    """Rows of the result with headings in the language of the question."""
    if not out.rows or len(out.rows) * len(out.rows[0]) < 2:
        return None
    ar, m = int(lang == "ar"), out.meaning
    plain, shown = names_only(m), len(out.rows) if m.group_by == "vessel" else MAX_ROWS
    fields = DATASETS[m.dataset or "positions"].fields

    def heading(key: str) -> str:
        if key == "value":
            if m.metric == "gap":
                counted = m.agg in ("count", "list")
                return ("Gaps", "الانقطاعات")[ar] if counted else _LABELS["gap_hours"][ar]
            if m.metric in _VALUE:
                return _VALUE[m.metric][ar]
            key = m.metric if m.metric in fields else "value"
        f = fields.get(key)
        return (f.ar if ar else f.en) if f else _LABELS.get(key, (key, key))[ar]

    keys = [k for k in out.rows[0] if any(r.get(k) is not None for r in out.rows)]
    keys = [k for k in keys if not (plain and k == "value")]
    names = {
        r[k]: next((i.name for i in store.index.by_id.get(str(r[k]), []) if i.name), None)
        for k in ("mmsi", "vessel")
        if k in keys
        for r in out.rows
        if r[k] is not None
    }
    id_key = next((k for k in ("vessel", "mmsi") if k in keys), None)
    named = id_key is not None and any(names.values()) and "name" not in keys
    columns = [_LABELS["vessel"][ar]] if named else []
    for k in keys:
        columns.append(_LABELS["mmsi"][ar] if named and k == id_key else heading(k))
    rows = [
        ([names.get(r[id_key]) or ""] if named and id_key else []) + [_cell(r[k]) for k in keys]
        for r in out.rows[:shown]
    ]
    return {
        "columns": columns,
        "rows": rows,
        "more": max(0, len(out.rows) - shown) + out.truncated,
    }


def track(out: Outcome, store: Store) -> dict[str, Any]:
    """Positions, speeds and gaps of the one vessel the answer is about."""
    m = out.meaning
    if len(out.vessels) != 1 or m.dataset != "positions" or m.metric not in POSITION_METRICS:
        return {}
    query = _Query(store, m, DATASETS["positions"], out.vessels)
    n = store.rows(f"SELECT count(*) n FROM {query.base()}", query.params)[0]["n"]
    if n < 2:
        return {}
    step = max(1, -(-n // MAX_POINTS))
    rows = store.rows(
        f'SELECT "time", speed, lat, lon FROM (SELECT *, row_number() OVER (ORDER BY "time") AS i '
        f'FROM {query.base()}) WHERE i % {step} = 1 OR i = {n} OR {step} = 1 ORDER BY "time"',
        query.params,
    )
    gaps = store.rows(
        'SELECT prev_time AS "from", "time" AS "to", gap_hours FROM '
        f"{query.steps()} WHERE gap_hours > {DEFAULT_GAP_HOURS} ORDER BY gap_hours DESC LIMIT 30",
        query.params,
    )
    return {
        "vessel": out.vessels[0].label,
        "of": n,
        "speed": [[_cell(r["time"]), _cell(r["speed"])] for r in rows if r["speed"] is not None],
        "track": [
            [round(r["lat"], 5), round(r["lon"], 5), _cell(r["time"])]
            for r in rows
            if r["lat"] is not None and r["lon"] is not None
        ],
        "gaps": sorted([_cell(g["from"]), _cell(g["to"]), round(g["gap_hours"], 1)] for g in gaps),
    }


def visual(out: Outcome, store: Store, lang: str) -> dict[str, Any] | None:
    """Everything there is to draw, or None."""
    if out.status != "ok":
        return None
    data: dict[str, Any] = dict(track(out, store))
    t = table(out, store, lang)
    if t:
        data["table"] = t
    return data or None
