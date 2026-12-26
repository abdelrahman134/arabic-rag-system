"""Questions about relations between rows: near each other, in an area, identity, gap causes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.understanding.execute import Outcome, _Query

RELATIONS = ("nearby", "in_area", "identity_conflicts", "gap_cause", "around_events")
#: Conditions that belong to a relation, not to a column.
RELATION_FIELDS = ("radius_km", "minutes")
RADIUS_KM, MINUTES = 2.0, 30.0  # used, and stated, when the question gives none
EVENT_RADIUS_KM, EVENT_MINUTES = 20.0, 360.0
_IDENTITY_TABLES = ("tracked", "contacts", "military")


def _km(a: str, b: str) -> str:
    """Haversine distance in km between two (lat, lon) column prefixes."""
    return (
        f"2 * 6371.0088 * asin(sqrt(least(1.0, pow(sin(radians({b}lat - {a}lat) / 2), 2) + "
        f"cos(radians({a}lat)) * cos(radians({b}lat)) * "
        f"pow(sin(radians({b}lon - {a}lon) / 2), 2))))"
    )


def run_relation(x: _Query) -> Outcome:
    """Rows of a relation; every limit used is in ``Outcome.limits``."""
    return {
        "nearby": _nearby,
        "in_area": _in_area,
        "identity_conflicts": _identity,
        "gap_cause": _gap_cause,
        "around_events": _around_events,
    }[x.m.metric or ""](x)


def _outcome(x: _Query, sql: str, params: list[Any], **limits: float) -> Outcome:
    from app.understanding.execute import Outcome

    rows = x.store.rows(sql, params)
    return Outcome("ok", x.m, vessels=x.vessels, rows=rows, sql=sql, params=params, limits=limits)


def _nearby(x: _Query) -> Outcome:
    from app.understanding.execute import Cannot

    if x.m.record_id:
        return _near_record(x)
    radius, minutes = x.near.get("radius_km", RADIUS_KM), x.near.get("minutes", MINUTES)
    if x.d.name != "positions":
        raise Cannot("metric", "nearby")
    ids = [v.mmsi for v in x.vessels]
    who = ""
    if len(ids) == 1:
        who = " AND (a.mmsi = ? OR b.mmsi = ?)"
    elif ids:
        who = f" AND a.mmsi IN ({_marks(ids)}) AND b.mmsi IN ({_marks(ids)})"
    rel, own = x.everyone()
    sql = (
        "SELECT a_mmsi, b_mmsi, count(*) AS pairs, min(km) AS km, "
        'arg_min("time", km) AS "time" FROM ('
        f'SELECT a.mmsi AS a_mmsi, b.mmsi AS b_mmsi, a."time" AS "time", {_km("a.", "b.")} AS km '
        f"FROM {rel} a JOIN {rel} b ON a.mmsi < b.mmsi "
        'AND abs(date_diff(\'second\', a."time", b."time")) <= ? * 60 '
        f"AND abs(a.lat - b.lat) <= ?{who}) WHERE km <= ? GROUP BY 1, 2 ORDER BY km"
    )
    params = [*own, *own, minutes, radius / 110.0, *ids, *ids, radius]
    return _outcome(x, sql, params, radius_km=radius, minutes=minutes)


def _near_record(x: _Query) -> Outcome:
    from app.understanding.execute import Cannot

    if not {"lat", "lon"} <= set(x.d.fields) or not x.d.time:
        raise Cannot("metric", "nearby")
    radius = x.near.get("radius_km", EVENT_RADIUS_KM)
    minutes = x.near.get("minutes", EVENT_MINUTES)
    km = _km("e.", "p.")
    sql = (
        f'SELECT p.mmsi AS mmsi, min({km}) AS km, arg_min(p."time", {km}) '
        f'AS "time", count(*) AS pairs FROM "{x.d.name}" e JOIN "positions" p ON '
        f'abs(date_diff(\'second\', e."{x.d.time}", p."time")) <= ? * 60 '
        f"WHERE lower(e.id) = lower(?) AND {km} <= ? GROUP BY 1 ORDER BY km"
    )
    return _outcome(x, sql, [minutes, x.m.record_id, radius], radius_km=radius, minutes=minutes)


def _in_area(x: _Query) -> Outcome:
    from app.understanding.execute import Cannot

    if not {"lat", "lon"} <= set(x.d.fields):
        raise Cannot("metric", "in_area")
    area = x.m.area
    who = "mmsi" if x.d.vessel_id else "NULL"
    seen = (
        f'min("{x.d.time}") AS first, max("{x.d.time}") AS last'
        if x.d.time
        else ("NULL AS first, NULL AS last")
    )
    if len(area) == 2:
        radius = x.near.get("radius_km")
        if radius is None:
            raise Cannot("radius", "")
        centre = "(SELECT CAST(? AS DOUBLE) AS lat, CAST(? AS DOUBLE) AS lon)"
        sql = (
            f"SELECT {who} AS mmsi, count(*) AS n, {seen} FROM {x.base()} p, {centre} c "
            f"WHERE {_km('c.', 'p.')} <= ? GROUP BY 1 ORDER BY n DESC, 1"
        )
        return _outcome(x, sql, [*x.params, *area, radius], radius_km=radius)
    if len(area) == 4:
        lat, lon = sorted((area[0], area[2])), sorted((area[1], area[3]))
        sql = (
            f"SELECT {who} AS mmsi, count(*) AS n, {seen} FROM {x.base()} p "
            "WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? GROUP BY 1 ORDER BY n DESC, 1"
        )
        return _outcome(x, sql, [*x.params, *lat, *lon])
    raise Cannot("area", "")


def _identity(x: _Query) -> Outcome:
    tables = [t for t in _IDENTITY_TABLES if t in x.store.datasets]
    union = " UNION ".join(f'SELECT DISTINCT mmsi, name FROM "{t}"' for t in tables)
    only = f" WHERE mmsi IN ({_marks(x.vessels)}) OR upper(name) IN ({_marks(x.vessels)})"
    params: list[Any] = []
    if x.vessels:
        union = f"SELECT * FROM ({union}){only}"
        params = [v.mmsi for v in x.vessels] + [(v.name or "").upper() for v in x.vessels]
    sql = (
        f"WITH ids AS ({union}) "
        "SELECT 'name' AS shared, upper(name) AS value, string_agg(DISTINCT mmsi, ', ') AS others "
        "FROM ids WHERE name IS NOT NULL AND mmsi IS NOT NULL GROUP BY upper(name) "
        "HAVING count(DISTINCT mmsi) > 1 UNION ALL "
        "SELECT 'mmsi', mmsi, string_agg(DISTINCT upper(name), ', ') "
        "FROM ids WHERE name IS NOT NULL AND mmsi IS NOT NULL GROUP BY mmsi "
        "HAVING count(DISTINCT upper(name)) > 1 ORDER BY 1 DESC, 2"
    )
    return _outcome(x, sql, params)


def _gap_cause(x: _Query) -> Outcome:
    if not x.vessels:
        from app.understanding.execute import Cannot

        raise Cannot("vessel", "")
    sql = (
        'SELECT mmsi, prev_time AS "from", "time" AS "to", gap_hours FROM '
        f"{x.steps()} WHERE gap_hours IS NOT NULL ORDER BY gap_hours DESC LIMIT 1"
    )
    return _outcome(x, sql, x.params)


def _around_events(x: _Query) -> Outcome:
    from app.understanding.execute import Cannot

    if not x.vessels:
        raise Cannot("vessel", "")
    if "events" not in x.store.datasets or "positions" not in x.store.datasets:
        raise Cannot("metric", "around_events")
    minutes = x.near.get("minutes", EVENT_MINUTES)
    ids = [v.mmsi for v in x.vessels]
    sql = (
        'SELECT e.id AS id, e.kind AS kind, e."time" AS "time", e.mmsi AS mmsi, '
        "count(p.mmsi) AS n, avg(p.speed) AS speed "
        'FROM "events" e LEFT JOIN "positions" p ON p.mmsi = e.mmsi AND '
        'abs(date_diff(\'second\', e."time", p."time")) <= ? * 60 '
        f'WHERE e.mmsi IN ({_marks(ids)}) GROUP BY ALL ORDER BY e."time"'
    )
    return _outcome(x, sql, [minutes, *ids], minutes=minutes)


def _marks(items: Any) -> str:
    return ", ".join("?" * len(items))
