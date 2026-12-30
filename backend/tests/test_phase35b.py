"""Phase 35b: facts that are not stored, names of ships, one average, periods without data."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from app.understanding.answer import write
from app.understanding.execute import run
from app.understanding.meaning import Meaning
from app.understanding.service import Understanding
from app.understanding.store import Store, store_from_rows
from app.understanding.visual import visual
from eval.ssb.synthetic.build_examples import fixture_index
from eval.ssb.synthetic.generate import build
from tests.test_understanding_execute import TABLES
from tests.test_understanding_parser import VALUES, flt, parser

NUMBER = {"dataset": "tracked", "metric": "records", "agg": "count"}


@pytest.fixture(scope="module")
def store() -> Iterator[Store]:
    t = build()
    with store_from_rows({v: t[k] for k, v in TABLES.items()}) as s:
        yield s


def read(q: str, *raw: dict[str, Any], **more: Any) -> Any:
    index = fixture_index()
    index.values = VALUES
    p, calls = parser(*(json.dumps({"domain": "vessel_data"} | r) for r in raw), **more)
    return p.parse(q, index), calls


def answer(store: Store, lang: str = "en", **m: Any) -> str:
    return write(run(Meaning(domain="vessel_data", **m).canonical(), store), store, lang)


# ---- 1: a fact that no table holds
OWNER = {"get": "owner", "kind": "not stored"}


@pytest.mark.parametrize(
    ("raw", "asks", "stored", "want"),
    [
        ({"vessels": ["AMAL 7"], "not_stored": "owner"}, OWNER, "yes", "owner"),  # both say it
        ({"metric": "flag", "vessels": ["AMAL 7"]}, OWNER, "no", "owner"),  # one: looked up
        ({"metric": "flag", "vessels": ["AMAL 7"]}, OWNER, "yes", ""),
        ({"metric": "flag", "vessels": ["AMAL 7"]}, OWNER | {"get": "captain"}, "no", ""),
        ({"metric": "flag", "vessels": ["AMAL 7"]}, {"kind": "value"}, "no", ""),
    ],
)
def test_a_fact_that_is_not_stored(raw: Any, asks: Any, stored: str, want: str) -> None:
    r, _ = read("Who is the owner zxcv of AMAL 7?", raw, asks=asks, stored=stored)
    assert r.meaning.not_stored == want and r.meaning.vessels == ["AMAL 7"]
    assert (r.meaning.metric is None) == bool(want)


@pytest.mark.parametrize(("stored", "want"), [("no", "litres of diesel"), ("yes", "")])
def test_a_count_of_records_for_an_asked_value_is_looked_up(stored: str, want: str) -> None:
    asks = {"get": "litres of diesel", "kind": "value"}
    raw = {"dataset": "positions", "metric": "records", "agg": "count", "vessels": ["AMAL 7"]}
    r, _ = read("How many litres of diesel zxcv in AMAL 7?", raw, asks=asks, stored=stored)
    assert r.meaning.not_stored == want


def test_a_small_word_in_another_form_does_not_lose_the_fact() -> None:
    asks = {"get": "كم لتر سولار", "kind": "not stored"}
    raw = {"dataset": "positions", "metric": "records", "agg": "count", "vessels": ["AMAL 7"]}
    r, _ = read("كام لتر سولار zxcv في AMAL 7؟", raw, asks=asks, stored="no")
    assert r.meaning.not_stored == "لتر سولار"


def test_a_stored_fact_is_read_again() -> None:
    r, calls = read(
        "What is the nationality zxcv of AMAL 7?",
        {"vessels": ["AMAL 7"], "not_stored": "nationality"},
        {"dataset": "tracked", "metric": "flag", "vessels": ["AMAL 7"]},
        asks={"get": "nationality", "kind": "value"},
    )
    assert r.meaning.metric == "flag" and not r.meaning.not_stored
    assert "is a stored fact" in calls[1]["context"]


@pytest.mark.parametrize(("lang", "said"), [("en", "not recorded"), ("ar", "غير مسجلة")])
def test_the_answer_offers_no_similar_field(lang: str, said: str) -> None:
    r, _ = read("Who is the owner zxcv of LINA MARINE?",
                {"vessels": ["LINA MARINE"], "not_stored": "owner"}, asks=OWNER)  # fmt: skip
    u = Understanding._not_stored(r, r.meaning, lang)
    assert u.text and said in u.text and "owner" in u.text and "LINA MARINE" in u.text
    assert "Panama" not in u.text and "بنما" not in u.text and u.answer_state


# ---- 2: which ships
@pytest.mark.parametrize(("kind", "group"), [("names", "vessel"), ("ships", None), ("", None)])
def test_which_ships_gives_their_names(kind: str, group: str | None) -> None:
    raw = NUMBER | {"filters": [flt("flag", "Panama", "Panama")]}
    asks = {"get": "Which tracked ships", "kind": kind, "per": "nothing"}
    r, _ = read("Which tracked ships zxcv are from Panama?", raw, asks=asks)
    assert r.meaning.group_by == group


def test_a_list_of_ships_is_not_split_by_the_flag_it_asks_for() -> None:
    raw = NUMBER | {"filters": [flt("flag", "Panama", "Panama")], "group_by": "flag"}
    asks = {"get": "List the ships", "kind": "names", "split": "from Panama", "per": "flag"}
    r, _ = read("List the ships zxcv from Panama", raw, asks=asks)
    assert r.meaning.group_by == "vessel"


def test_a_short_list_names_every_ship(store: Store) -> None:
    flag = [{"field": "flag", "value": "Panama"}]
    text = answer(store, dataset="tracked", metric="records", agg="list", filters=flag)
    assert text.startswith("2 tracked vessels (flag: Panama):")
    assert "- BLUE HERON (MMSI" in text and "- LINA MARINE (MMSI" in text and "|" not in text


@pytest.mark.parametrize(("lang", "more"), [("en", "first 20 of 90"), ("ar", "أول 20 من 90")])
def test_a_long_list_shows_twenty_and_exports_all(store: Store, lang: str, more: str) -> None:
    m = Meaning(domain="vessel_data", dataset="contacts", group_by="vessel").canonical()
    out = run(m, store)
    text = write(out, store, lang)
    assert text.startswith("90 ") and text.count("\n- ") == 20 and more in text and "CSV" in text
    data = visual(out, store, lang)
    assert data and len(data["table"]["rows"]) == 90 and data["table"]["more"] == 0
    assert len(data["table"]["columns"]) == 2  # name and MMSI, no column of ones


# ---- 3: one average, one number for each ship
def test_an_average_is_split_only_when_asked() -> None:
    raw = {"dataset": "contacts", "metric": "speed", "agg": "avg", "group_by": "ship_type"}
    for per, want in ((("", "nothing"), None), (("for each type", "ship_type"), "ship_type")):
        asks = {"split": per[0], "per": per[1]}
        r, _ = read("Average speed zxcv of the other ships for each type?", raw, asks=asks)
        assert r.meaning.group_by == want


def test_a_split_without_its_words_is_looked_at_once_more() -> None:
    raw = {"dataset": "contacts", "metric": "speed", "agg": "avg", "group_by": "ship_type"}
    asks = {"split": "of the other ships", "per": "ship_type"}
    r, _ = read("Average speed zxcv of the other ships?", raw, asks=asks,
                per='{"words":"","per":"nothing"}')  # fmt: skip
    assert r.meaning.group_by is None


def test_a_lost_split_comes_back() -> None:
    raw = {"dataset": "contacts", "metric": "records", "agg": "count"}
    asks = {"split": "for each flag", "per": "flag", "kind": "ships"}
    r, _ = read("The other ships zxcv for each flag?", raw, asks=asks)
    assert r.meaning.group_by == "flag"


def test_two_ships_and_two_severities_give_a_number_for_each_ship(store: Store) -> None:
    q = "Info or warning events zxcv of AMAL 7 and of PEARL KARIM?"
    raw = {
        "dataset": "events", "metric": "records", "agg": "count", "group_by": "severity",
        "vessels": ["AMAL 7", "PEARL KARIM"],
        "filters": [flt("severity", "info", "Info"), flt("severity", "warning", "warning")],
    }  # fmt: skip
    r, _ = read(q, raw, asks={"split": "", "per": "nothing"})
    assert r.meaning.group_by is None and r.meaning.compare
    text = write(run(r.meaning, store, r.known), store, "en")
    assert "PEARL KARIM" in text and "AMAL 7" in text and "| info |" not in text


# ---- 4: periods
def test_a_period_without_data_is_not_zero(store: Store) -> None:
    m = {"dataset": "positions", "metric": "records", "agg": "count", "vessels": ["ZAYTUNA"],
         "date_from": "2025-02-01", "date_to": "2025-02-28"}  # fmt: skip
    text = answer(store, **m)
    assert "no matching AIS fixes" in text and "2026-11" in text and "There are 0" not in text
    assert "ZAYTUNA (MMSI 672770010) covers" in text
    assert "لا توجد" in answer(store, "ar", **m)


def test_a_real_zero_names_the_period_of_the_data(store: Store) -> None:
    where = [("place", "Aqaba"), ("vessel_type", "Corvette")]
    text = answer(
        store, dataset="sightings", metric="records", agg="count",
        filters=[{"field": f, "value": v} for f, v in where],
        date_from="2026-10-01", date_to="2026-10-02",
    )  # fmt: skip
    assert "There are 0" in text and "The data covers 2025-07-06" in text


@pytest.mark.parametrize(
    ("q", "raw", "span"),
    [
        ("Sightings zxcv for each navy in 2026?",
         {"group_by": "navy", "having": {"from": "in 2026", "op": "=", "value": 2026}},
         ("2026-01-01", "2026-12-31")),
        ("Sightings zxcv in 2026?", {"date_from": "2026-01-01", "date_to": "2026-12-31"},
         ("2026-01-01", "2026-12-31")),
        ("Sightings zxcv in 2026?", {}, ("2026-01-01", "2026-12-31")),
        ("Sightings zxcv from 2025 to 2026?", {"date_from": "2025-01-01"},
         ("2025-01-01", "2026-12-31")),
        ("Sightings zxcv until 2025?", {"date_to": "2025-12-31"}, (None, "2025-12-31")),
    ],
)  # fmt: skip
def test_a_year_is_a_period(q: str, raw: dict[str, Any], span: tuple[str | None, str]) -> None:
    base = {"dataset": "sightings", "metric": "records", "agg": "count"}
    r, _ = read(q, base | raw, per='{"words":"for each navy","per":"navy"}')
    assert (r.meaning.date_from, r.meaning.date_to) == span
    assert not r.unmet and r.meaning.having is None


def test_a_large_count_and_a_year_built_stay_what_they_are() -> None:
    raw = {"dataset": "positions", "metric": "records", "agg": "count", "group_by": "vessel",
           "having": {"from": "more than 2000", "op": ">", "value": 2000}}  # fmt: skip
    r, _ = read("Which ships zxcv have more than 2000 fixes?", raw,
                per='{"words":"Which ships","per":"vessel"}')  # fmt: skip
    assert r.meaning.having and r.meaning.having.value == 2000 and not r.meaning.date_from
    raw = NUMBER | {"filters": [flt("built", "2016", "built in 2016")]}
    r, _ = read("How many tracked ships zxcv were built in 2016?", raw)
    assert not r.meaning.date_from and len(r.meaning.filters) == 1


# ---- 5: one short check for a usual question
def test_a_usual_question_needs_two_calls() -> None:
    seen: list[str] = []
    p, _ = parser(json.dumps({"domain": "vessel_data"} | NUMBER | {"group_by": "flag"}),
                  asks={"split": "by flag", "per": "flag"})  # fmt: skip
    model = p.complete
    p.complete = lambda prompt, values: (seen.append(prompt.name), model(prompt, values))[1]
    r = p.parse("Tracked ships zxcv by flag?", fixture_index())
    assert r.meaning and r.meaning.group_by == "flag" and seen == ["parse", "asks"]
