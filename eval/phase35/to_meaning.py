"""A query of ``eval.phase35.truth`` as the Meaning that the application should read."""

from __future__ import annotations

from typing import Any

from app.understanding.meaning import Meaning

TABLE = {
    "positions": "positions",
    "tracked_vessels": "tracked",
    "vessel_events": "events",
    "area_contacts": "contacts",
    "military_contacts": "military",
    "ship_sightings": "sightings",
}
COLUMN = {
    "bound_for_egypt": "dest_is_egypt",
    "times_observed": "observations",
    "date": "time",
}


def meaning(
    q: dict[str, Any], said: list[str] | None = None, having: str = ""
) -> Meaning:
    """``said``: the words that state each condition, in the order of the query."""
    words = iter(said or [])
    d: dict[str, Any] = {
        "domain": "vessel_data",
        "dataset": TABLE[q["table"]],
        "filters": [],
    }
    for c, op, v in q.get("where") or []:
        if c == "date":
            if op == "between":
                d["date_from"], d["date_to"] = v
            else:
                d["date_to" if op in ("<", "<=") else "date_from"] = v
                if op == "=":
                    d["date_to"] = v
            continue
        if c == "vessel" and op in ("=", "in"):
            d["vessels"] = v if op == "in" else [v]
            continue
        field = "mmsi" if c == "vessel" else COLUMN.get(c, c)
        many = v if op in ("in", "not_in", "between") else [v]
        ops = {"in": ["="] * 9, "not_in": ["!="] * 9, "between": [">=", "<="]}.get(
            op, [op]
        )
        for x, o in zip(many, ops, strict=False):
            text = {True: "yes", False: "no"}[x] if isinstance(x, bool) else str(x)
            d["filters"].append(
                {"from": next(words, ""), "field": field, "op": o, "value": text}
            )
    ask, col = q["ask"], COLUMN.get(q.get("column", ""), q.get("column"))
    if ask == "count":
        d |= {"metric": "records", "agg": "count"}
    elif ask == "list":
        d |= {"metric": "records", "agg": "list"}
    elif ask == "count_different":
        d |= {"metric": "vessels", "agg": "count"} if col in ("vessel", "ship", "name") else {
            "metric": "active_days" if col == "day" else col, "agg": "different"}  # fmt: skip
    elif ask == "per":
        d |= {"metric": "records", "agg": "count"}
        d["group_by"] = (
            "vessel" if q["by"] in ("vessel", "ship") else COLUMN.get(q["by"], q["by"])
        )
        if q.get("top"):
            d |= {"order": "desc", "limit": q["top"]}
        if q.get("having"):
            d["having"] = {
                "from": having,
                "op": q["having"][0],
                "value": q["having"][1],
            }
    elif ask in ("top", "which_max", "which_min"):
        up = ask == "which_min"
        d |= {"metric": col, "agg": "min" if up else "max", "group_by": "vessel",
              "order": "asc" if up else "desc", "limit": q.get("top", 1)}  # fmt: skip
    elif ask in ("max", "min", "avg", "sum"):
        d |= {"metric": col, "agg": ask}
    elif ask in ("first_date", "last_date"):
        d |= {"metric": "time", "agg": "min" if ask == "first_date" else "max"}
    elif ask == "distance":
        d |= {"metric": "distance", "agg": "sum"}
    elif ask == "longest_gap":
        d |= {"metric": "gap", "agg": "max"}
    elif ask == "gaps_longer_than":
        d |= {"metric": "gap", "agg": "count"}
        d["filters"].append({"from": next(words, ""), "field": "gap_hours", "op": ">", "value": f"{q['hours']:g}"})  # fmt: skip
    return Meaning.model_validate(d).canonical()
