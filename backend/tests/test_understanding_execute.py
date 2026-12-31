"""Meaning -> SQL -> answer, checked against truths computed without application code."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.understanding.answer import understood, write
from app.understanding.execute import run
from app.understanding.meaning import Meaning
from app.understanding.store import Store, store_from_rows
from eval.ssb.synthetic import scoring, truth
from eval.ssb.synthetic.build_examples import expected
from eval.ssb.synthetic.generate import build

TABLES = {
    "fixes": "positions",
    "vessels": "tracked",
    "events": "events",
    "area_contacts": "contacts",
    "ais_contacts": "military",
    "sightings": "sightings",
    "screening": "screening",
}
SETS = Path(truth.__file__).parent
CASES = [
    x
    for f in ("dev", "heldout")
    for x in yaml.safe_load((SETS / f"meanings_{f}.yaml").read_text(encoding="utf-8"))
    if x["m"].get("domain") != "documents"
]


@pytest.fixture(scope="module")
def store() -> Iterator[Store]:
    t = build()
    with store_from_rows({v: t[k] for k, v in TABLES.items()}) as s:
        yield s


def ask(store: Store, lang: str = "en", **m: Any) -> tuple[str, str]:
    out = run(Meaning(domain="vessel_data", **m).canonical(), store)
    return out.status, write(out, store, lang)


@pytest.mark.parametrize("lang", ["en", "ar"])
@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_correct_meaning_gives_the_known_answer_directly(
    store: Store, case: dict[str, Any], lang: str
) -> None:
    out = run(expected(case["m"]), store)
    text = write(out, store, lang)
    s = scoring.score(truth.compute(case["truth"]), text)
    assert s["direct"], (s["missing"], text)
    assert understood(out, store, lang)


def test_different_metrics_never_share_one_answer(store: Store) -> None:
    """Finding B: movement, distance, speed and gaps used to return the same dump."""
    v = ["GULF FALCON"]
    texts = [
        ask(store, metric=m, agg=a, vessels=v)[1]
        for m, a in (
            ("movement", None),
            ("distance", "sum"),
            ("speed", "avg"),
            ("gap", "max"),
            ("records", "count"),
            ("position", "max"),
            ("active_days", "count"),
        )
    ]
    assert len(set(texts)) == len(texts)


def test_gap_threshold_applies_to_the_named_vessel_only(store: Store) -> None:
    """Finding B: the threshold question used to ignore the vessel."""
    _, text = ask(
        store,
        metric="gap",
        agg="count",
        vessels=["NOUR ALBAHR"],
        filters=[{"field": "gap_hours", "op": ">", "value": "24"}],
    )
    assert "2 AIS gaps" in text and "longer than 24 hours" in text
    assert scoring.names_in(text) == {"NOUR ALBAHR"}


def test_every_constraint_is_stated_in_the_answer(store: Store) -> None:
    _, text = ask(
        store,
        dataset="events",
        metric="records",
        agg="count",
        vessels=["PEARL KARIM"],
        filters=[{"field": "severity", "value": "critical"}],
        date_from="2026-11-01",
        date_to="2026-11-30",
    )
    first = text.splitlines()[0]
    assert "PEARL KARIM" in first and "critical" in first and "2026-11-30" in first


@pytest.mark.parametrize(
    "extra",
    [
        {"filters": [{"field": "severity", "value": "purple"}], "dataset": "events"},
        {"filters": [{"field": "severity", "value": "warning"}], "dataset": "screening"},
        {"filters": [{"field": "gap_hours", "op": ">", "value": "5"}], "dataset": "events"},
    ],
)
def test_a_constraint_that_cannot_be_applied_is_never_dropped(
    store: Store, extra: dict[str, Any]
) -> None:
    status, text = ask(store, metric="records", agg="count", **extra)
    assert status == "cannot"
    assert not text.startswith("There are") and "[1]" not in text


def test_several_matching_vessels_are_all_named(store: Store) -> None:
    """ "Which military vessels are Greek?" used to show only the most recent record."""
    f = [{"field": "navy", "value": "Hellenic Navy"}]
    _, text = ask(store, dataset="military", metric="details", filters=f)
    want = {r["mmsi"] for r in store.rows("SELECT mmsi FROM military WHERE navy='Hellenic Navy'")}
    assert len(want) > 1 and all(str(x) in text for x in want)


def test_ambiguous_name_asks_and_unknown_name_says_so(store: Store) -> None:
    status, text = ask(store, "ar", metric="records", agg="count", vessels=["BLUE HERON"])
    assert status == "ambiguous" and "249990012" in text and "371100013" in text
    status, text = ask(store, metric="speed", agg="avg", vessels=["SILVER COMET"])
    assert status == "unknown_vessel" and "SILVER COMET" in text


def test_tracked_vessel_without_positions_is_not_reported_as_zero_speed(store: Store) -> None:
    status, text = ask(store, metric="speed", agg="avg", vessels=["DELTA QUEEN"])
    assert status == "empty" and "DELTA QUEEN" in text


def test_user_text_is_only_ever_a_parameter(store: Store) -> None:
    evil = "x' OR 1=1; DROP TABLE positions; --"
    before = store.rows("SELECT count(*) n FROM positions")[0]["n"]
    for m in (
        {
            "dataset": "sightings",
            "metric": "records",
            "filters": [{"field": "place", "value": evil}],
        },
        {"dataset": "events", "record_id": evil},
        {"metric": "records", "vessels": [evil]},
        {
            "metric": "gap",
            "agg": "count",
            "filters": [{"field": "gap_hours", "op": ">", "value": evil}],
        },
    ):
        out = run(Meaning(domain="vessel_data", **m).canonical(), store)  # type: ignore[arg-type]
        assert out.status in {"cannot", "empty", "unknown_vessel"}
        assert evil not in out.sql
    assert store.rows("SELECT count(*) n FROM positions")[0]["n"] == before


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_no_internal_names_reach_the_reader(store: Store, lang: str) -> None:
    for c in CASES:
        text = write(run(expected(c["m"]), store), store, lang)
        for word in ("vessel_key", "inside_eez", "dest_is_egypt", "gap_hours", "ais_gap", "cls"):
            assert word not in text, (c["id"], word)


def test_no_combination_of_table_measure_and_grouping_fails(store: Store) -> None:
    """The LLM may combine anything: the result is an answer or a clear message, never an error."""
    import random

    from app.understanding.layer import DATASETS
    from app.understanding.meaning import METRIC_NAMES, REGISTER
    from app.understanding.relations import RELATIONS

    pick = random.Random(34)
    plain = [m for m in METRIC_NAMES if m not in REGISTER and m not in RELATIONS]
    for _ in range(600):
        dataset = pick.choice(list(DATASETS))
        m = Meaning(
            domain="vessel_data", dataset=dataset, metric=pick.choice(plain),
            agg=pick.choice([None, "count", "min", "max", "avg", "sum", "range", "list", "value"]),
            group_by=pick.choice([None, "vessel", "day", "month", "severity"]),
            vessels=pick.choice([[], ["PEARL KARIM"]]),
        ).canonical()  # fmt: skip
        out = run(m, store)
        assert write(out, store, "en") and write(out, store, "ar")


def test_a_list_of_records_shows_rows_and_the_true_total(store: Store) -> None:
    m = Meaning.model_validate(
        {"domain": "vessel_data", "dataset": "events", "metric": "records", "agg": "list",
         "filters": [{"field": "severity", "op": "=", "value": "critical"}]}
    ).canonical()  # fmt: skip
    text = write(run(m, store), store, "en")
    assert (
        "There are 41 vessel events" in text
        and "first 10" in text
        and text.count("| Critical") + text.count("| critical") >= 10
    )


# ---------------------------------------------------------------- Phase 35: missing abilities
@pytest.mark.parametrize(
    ("m", "query"),
    [
        ({"dataset": "contacts", "metric": "flag", "agg": "different"},
         {"table": "area_contacts", "ask": "count_different", "column": "flag"}),
        ({"dataset": "contacts", "metric": "destination", "agg": "different",
          "filters": [{"field": "flag", "op": "!=", "value": "Greek"}]},
         {"table": "area_contacts", "ask": "count_different", "column": "destination",
          "where": [["flag", "!=", "Greece"]]}),
        ({"dataset": "sightings", "metric": "navy", "agg": "different"},
         {"table": "ship_sightings", "ask": "count_different", "column": "navy"}),
        ({"dataset": "sightings", "metric": "ship", "agg": "different"},
         {"table": "ship_sightings", "ask": "count_different", "column": "ship"}),
        ({"dataset": "events", "metric": "kind", "agg": "different",
          "filters": [{"field": "severity", "value": "critical"}]},
         {"table": "vessel_events", "ask": "count_different", "column": "kind",
          "where": [["severity", "=", "critical"]]}),
        # the busiest days, not the first days of the calendar
        ({"dataset": "positions", "metric": "records", "group_by": "day", "order": "desc",
          "limit": 3, "filters": [{"field": "speed", "op": ">", "value": "14"}]},
         {"table": "positions", "ask": "per", "by": "day", "top": 3, "where": [["speed", ">", 14]]}),
        ({"dataset": "positions", "metric": "records", "agg": "count",
          "filters": [{"field": "mmsi", "op": "!=", "value": "CEDAR TRADER"}]},
         {"table": "positions", "ask": "count", "where": [["vessel", "!=", "CEDAR TRADER"]]}),
        ({"dataset": "events", "metric": "time", "agg": "different"},
         {"table": "vessel_events", "ask": "count_different", "column": "day"}),
        ({"dataset": "events", "metric": "records", "group_by": "vessel",
          "having": {"op": ">", "value": 10}},
         {"table": "vessel_events", "ask": "per", "by": "vessel", "having": [">", 10]}),
        ({"dataset": "contacts", "metric": "records", "group_by": "flag",
          "having": {"op": ">=", "value": 10}},
         {"table": "area_contacts", "ask": "per", "by": "flag", "having": [">=", 10]}),
        ({"dataset": "sightings", "metric": "records", "group_by": "navy",
          "filters": [{"field": "place", "value": "Djibouti"}, {"field": "place", "value": "Piraeus"}]},
         {"table": "ship_sightings", "ask": "per", "by": "navy",
          "where": [["place", "in", ["Djibouti", "Piraeus"]]]}),
        ({"dataset": "contacts", "metric": "records",
          "filters": [{"field": "flag", "value": "Greek"}, {"field": "flag", "value": "بنمية"}]},
         {"table": "area_contacts", "ask": "count", "where": [["flag", "in", ["Greece", "Panama"]]]}),
        ({"dataset": "contacts", "metric": "records",
          "filters": [{"field": "flag", "op": "!=", "value": "Egypt"},
                      {"field": "flag", "op": "!=", "value": "Malta"}]},
         {"table": "area_contacts", "ask": "count", "where": [["flag", "not_in", ["Egypt", "Malta"]]]}),
        ({"dataset": "events", "metric": "records", "group_by": "vessel",
          "filters": [{"field": "severity", "op": "!=", "value": "critical"}]},
         {"table": "vessel_events", "ask": "per", "by": "vessel",
          "where": [["severity", "!=", "critical"]]}),
    ],
)  # fmt: skip
@pytest.mark.parametrize("lang", ["en", "ar"])
def test_new_abilities_give_the_known_answer(
    store: Store, m: dict[str, Any], query: dict[str, Any], lang: str
) -> None:
    from eval.phase35 import score
    from eval.phase35 import truth as known

    _, text = ask(store, lang, **m)
    assert score.verdict(known.expected(query), {"text": text}) == ("right", []), text


def test_a_known_country_that_no_ship_has_counts_nothing(store: Store) -> None:
    raw = {"dataset": "contacts", "metric": "records", "agg": "count"}
    _, text = ask(store, **raw, filters=[{"field": "flag", "value": "Norwegian"}])
    assert "0" in text and "Norway" in text


def test_details_of_several_records_start_with_the_most_recent() -> None:
    rows = [
        {"id": f"e{i}", "mmsi": "622110001", "kind": "ais_gap", "severity": "info",
         "occurred_at": f"2026-12-{day:02d}T00:00:00Z"}
        for i, day in enumerate((8, 13, 2))
    ]  # fmt: skip
    with store_from_rows({"events": rows}) as store:
        m = Meaning(
            domain="vessel_data", dataset="events", metric="details", vessels=["622110001"]
        ).canonical()
        out = run(m, store)
        assert [r["id"] for r in out.rows] == ["e1", "e0", "e2"]
        assert "2026-12-13" in write(out, store, "en")
