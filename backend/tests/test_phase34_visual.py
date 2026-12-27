"""Table, chart and track beside a vessel answer."""

from __future__ import annotations

from typing import Any

from app.understanding.execute import run
from app.understanding.meaning import Meaning
from app.understanding.store import Store
from app.understanding.visual import MAX_POINTS, visual
from eval.ssb.synthetic.build_examples import expected
from tests.test_understanding_execute import CASES, store  # noqa: F401 - fixture


def _visual(store: Store, lang: str = "en", **m: Any) -> dict[str, Any] | None:  # noqa: F811
    return visual(run(Meaning(domain="vessel_data", **m).canonical(), store), store, lang)


def test_one_vessel_gets_speed_track_and_gaps(store: Store) -> None:  # noqa: F811
    v = _visual(store, dataset="positions", metric="speed", agg="max", vessels=["PEARL KARIM"])
    assert v is not None and v["vessel"] == "PEARL KARIM"
    assert 2 <= len(v["track"]) <= MAX_POINTS + 1 and len(v["speed"]) >= 2
    assert v["track"] == sorted(v["track"], key=lambda p: p[2])
    n = store.rows("SELECT count(*) n, max(speed) s FROM positions WHERE mmsi = ?",
                   [run(Meaning(domain="vessel_data", metric="speed", agg="max", vessels=["PEARL KARIM"]).canonical(), store).vessels[0].mmsi])[0]
    assert v["of"] == n["n"]


def test_the_period_of_the_question_limits_the_track(store: Store) -> None:  # noqa: F811
    whole = _visual(store, dataset="positions", metric="distance", vessels=["PEARL KARIM"])
    assert whole
    day = whole["track"][len(whole["track"]) // 2][2][:10]
    one = _visual(store, dataset="positions", metric="distance", vessels=["PEARL KARIM"],
                  date_from=day, date_to=day)
    assert one is None or all(p[2].startswith(day) for p in one.get("track", []))


def test_ranking_is_a_table_with_names_and_no_track(store: Store) -> None:  # noqa: F811
    v = _visual(store, "ar", dataset="positions", metric="speed", agg="max", group_by="vessel",
                order="desc", limit=5)
    assert v is not None and "track" not in v
    t = v["table"]
    assert t["columns"][0] == "السفينة" and len(t["rows"]) == 5
    assert all(len(r) == len(t["columns"]) for r in t["rows"])


def test_every_known_question_can_be_drawn(store: Store) -> None:  # noqa: F811
    import json

    for c in CASES:
        v = visual(run(expected(c["m"]), store), store, "en")
        json.dumps(v)
        if v and "table" in v:
            assert len(v["table"]["rows"]) <= 50, c["id"]
            assert all(len(r) == len(v["table"]["columns"]) for r in v["table"]["rows"])
