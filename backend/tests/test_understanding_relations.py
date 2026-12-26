"""Relations between rows, checked against truths computed here without application code."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from math import asin, cos, radians, sin, sqrt
from typing import Any

import pytest

from app.understanding.answer import understood, write
from app.understanding.execute import Outcome, run
from app.understanding.meaning import Meaning
from app.understanding.parser import check
from app.understanding.slots import extract, numbers_in
from app.understanding.store import Store, store_from_rows
from eval.ssb.synthetic.build_examples import fixture_index
from eval.ssb.synthetic.generate import build
from tests.test_understanding_execute import TABLES

RAW = build()


@pytest.fixture(scope="module")
def store() -> Iterator[Store]:
    with store_from_rows({v: RAW[k] for k, v in TABLES.items()}) as s:
        yield s


def ask(store: Store, **m: Any) -> Outcome:
    return run(Meaning(domain="vessel_data", **m).canonical(), store)


def km(a: float, b: float, c: float, d: float) -> float:
    a, b, c, d = map(radians, (a, b, c, d))
    h = sin((c - a) / 2) ** 2 + cos(a) * cos(c) * sin((d - b) / 2) ** 2
    return 2 * 6371.0088 * asin(sqrt(min(1.0, h)))


def tracks(store: Store) -> list[dict[str, Any]]:
    return store.rows('SELECT mmsi, lat, lon, "time" FROM positions WHERE lat IS NOT NULL')


def close_pairs(store: Store, radius: float, minutes: float) -> dict[tuple[str, str], int]:
    rows, out = tracks(store), defaultdict(int)
    for i, a in enumerate(rows):
        for b in rows[i + 1 :]:
            if a["mmsi"] == b["mmsi"]:
                continue
            if abs((a["time"] - b["time"]).total_seconds()) > minutes * 60:
                continue
            if km(a["lat"], a["lon"], b["lat"], b["lon"]) <= radius:
                out[tuple(sorted((a["mmsi"], b["mmsi"])))] += 1
    return dict(out)


def limits(radius: float, minutes: float) -> list[dict[str, str]]:
    return [
        {"field": "radius_km", "op": "<=", "value": str(radius)},
        {"field": "minutes", "op": "<=", "value": str(minutes)},
    ]


@pytest.mark.parametrize(("radius", "minutes"), [(2, 30), (50, 120), (300, 600)])
def test_nearby_pairs_match_brute_force(store: Store, radius: float, minutes: float) -> None:
    out = ask(store, metric="nearby", filters=limits(radius, minutes))
    got = {(r["a_mmsi"], r["b_mmsi"]): r["pairs"] for r in out.rows}
    assert got == close_pairs(store, radius, minutes)
    assert out.limits == {"radius_km": radius, "minutes": minutes}


def test_nearby_one_and_two_vessels(store: Store) -> None:
    truth = close_pairs(store, 300, 600)
    assert truth, "the fixture must contain close vessels for this test to mean anything"
    a, b = next(iter(truth))
    one = ask(store, metric="nearby", vessels=[a], filters=limits(300, 600))
    assert {(r["a_mmsi"], r["b_mmsi"]) for r in one.rows} == {p for p in truth if a in p}
    two = ask(store, metric="nearby", vessels=[a, b], filters=limits(300, 600))
    assert [(r["a_mmsi"], r["b_mmsi"]) for r in two.rows] == [(a, b)]


def test_nearby_states_the_default_limits_and_the_caution(store: Store) -> None:
    out = ask(store, metric="nearby", filters=limits(300, 600))
    en, ar = write(out, store, "en"), write(out, store, "ar")
    assert "within 300 km and within 600 minutes" in en and "does not prove" in en
    assert "ضمن 300 كم" in ar and "لا يثبت" in ar
    assert "within 2 km and within 30 minutes" in write(ask(store, metric="nearby"), store, "en")


def test_radius_and_box_match_brute_force(store: Store) -> None:
    rows = tracks(store)
    lat, lon = rows[0]["lat"], rows[0]["lon"]
    want: dict[str, int] = defaultdict(int)
    box: dict[str, int] = defaultdict(int)
    for r in rows:
        want[r["mmsi"]] += km(lat, lon, r["lat"], r["lon"]) <= 40
        box[r["mmsi"]] += abs(r["lat"] - lat) <= 1 and abs(r["lon"] - lon) <= 1
    f = [{"field": "radius_km", "op": "<=", "value": "40"}]
    out = ask(store, metric="in_area", area=[lat, lon], filters=f)
    assert {r["mmsi"]: r["n"] for r in out.rows} == {k: v for k, v in want.items() if v}
    out = ask(store, metric="in_area", area=[lat + 1, lon - 1, lat - 1, lon + 1])
    assert {r["mmsi"]: r["n"] for r in out.rows} == {k: v for k, v in box.items() if v}
    assert write(out, store, "ar") and understood(out, store, "en")


def test_area_without_place_or_radius_is_asked_back(store: Store) -> None:
    out = ask(store, metric="in_area", dataset="positions")
    assert out.status == "cannot" and "coordinates" in write(out, store, "en")
    out = ask(store, metric="in_area", area=[27.5, 33.0])
    assert "كيلومتر" in write(out, store, "ar")


def test_events_in_a_radius(store: Store) -> None:
    rows = [r for r in store.rows("SELECT lat, lon FROM events") if r["lat"] is not None]
    lat, lon = rows[0]["lat"], rows[0]["lon"]
    want = sum(km(lat, lon, r["lat"], r["lon"]) <= 100 for r in rows)
    f = [{"field": "radius_km", "op": "<=", "value": "100"}]
    out = ask(store, metric="in_area", dataset="events", area=[lat, lon], filters=f)
    assert sum(r["n"] for r in out.rows) == want


def test_identity_conflicts(store: Store) -> None:
    names, numbers = defaultdict(set), defaultdict(set)
    for t in ("vessels", "area_contacts", "ais_contacts"):
        for r in RAW[t]:
            if r["name"] and r["mmsi"]:
                names[r["name"].upper()].add(str(r["mmsi"]))
                numbers[str(r["mmsi"])].add(r["name"].upper())
    out = ask(store, metric="identity_conflicts")
    got = {(r["shared"], r["value"]) for r in out.rows}
    assert got == {("name", k) for k, v in names.items() if len(v) > 1} | {
        ("mmsi", k) for k, v in numbers.items() if len(v) > 1
    }
    assert "does not prove" in write(out, store, "en")


def test_gap_cause_is_never_invented(store: Store) -> None:
    out = ask(store, metric="gap_cause", vessels=["GULF FALCON"])
    en = write(out, store, "en")
    assert en.startswith("The data does not record why") and "75.50 hours" in en
    assert "لا تسجل البيانات سبب" in write(out, store, "ar")
    assert "Which vessel" in write(ask(store, metric="gap_cause"), store, "en")


def test_activity_around_events(store: Store) -> None:
    out = ask(store, metric="around_events", vessels=["AMAL 7"])
    mmsi = out.vessels[0].mmsi
    assert len(out.rows) == sum(mmsi in str(e["vessel_key"]) for e in RAW["events"])
    mine = [r["time"] for r in tracks(store) if r["mmsi"] == mmsi]
    for r in out.rows:
        assert r["n"] == sum(abs((t - r["time"]).total_seconds()) <= 6 * 3600 for t in mine)


def test_near_a_record(store: Store) -> None:
    ev = next(
        r for r in store.rows('SELECT id, lat, lon, "time" FROM events') if r["lat"] is not None
    )
    want = {
        r["mmsi"]
        for r in tracks(store)
        if abs((r["time"] - ev["time"]).total_seconds()) <= 600 * 60
        and km(ev["lat"], ev["lon"], r["lat"], r["lon"]) <= 300
    }
    m = {"metric": "nearby", "dataset": "events", "record_id": ev["id"]}
    out = ask(store, **m, filters=limits(300, 600))
    assert {r["mmsi"] for r in out.rows} == want


def test_relation_limits_are_never_dropped_silently(store: Store) -> None:
    f = [{"field": "radius_km", "op": "<=", "value": "5"}]
    assert ask(store, metric="speed", vessels=["AMAL 7"], filters=f).status == "cannot"


def test_coordinates_come_from_the_text() -> None:
    index = fixture_index()
    s = extract("ما السفن ضمن 10 كم من 27.5, 33.0؟")
    m = Meaning(domain="vessel_data", metric="in_area", area=[1.0, 2.0])
    out, _, unmet = check(m, s, index.link(s), index, None)
    assert out.area == [27.5, 33.0] and unmet == ["the number 10 in the question is not used"]
    s = extract("What is the speed at 27.5N 33.0E?")
    m = Meaning(domain="vessel_data", metric="speed")
    assert "coordinates" in check(m, s, index.link(s), index, None)[2][0]


def test_numbers_joined_to_arabic_letters() -> None:
    assert numbers_in("5 كم و60 دقيقة") == [5, 60]
    assert numbers_in("within 5km and 24h of B12 or 7X") == [5, 24]
    assert extract("من 2026-11-10 و2026-11-12").period == ("2026-11-10", "2026-11-12")
