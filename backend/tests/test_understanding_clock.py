"""Today, now and the last 24 hours: counted from the newest data, and said so in the answer."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.understanding.answer import freshness, write
from app.understanding.execute import run
from app.understanding.store import Store, store_from_rows
from tests.test_understanding_parser import parser

NOW = datetime(2026, 11, 23, 10, 30)


@pytest.fixture(scope="module")
def store() -> Iterator[Store]:
    fixes = [
        {"id": i, "mmsi": "622110001", "at": (NOW - timedelta(hours=h)).isoformat() + "Z",
         "sog": 5 + h / 10, "lat": 30.0, "lon": 32.0}
        for i, h in enumerate((0, 2, 9, 12, 23, 30, 60, 300))
    ]  # fmt: skip
    # one event with a later stamp does not move "today"
    events = [
        {"id": 1, "vessel_key": "mmsi:622110001", "event_type": "x", "severity": "info",
         "occurred_at": t}
        for t in ("2026-11-23T01:00:00Z", "2026-11-22T01:00:00Z", "2026-12-13T01:00:00Z")
    ]  # fmt: skip
    ship = {"vessel_key": "mmsi:622110001", "mmsi": "622110001", "name": "ALIA"}
    tables = {"positions": fixes, "events": events, "tracked": [ship | {"eta": "2026-11-23"}]}
    with store_from_rows(tables) as s:
        yield s


def ask(store: Store, q: str, clock: dict[str, Any] | None, **said: Any) -> tuple[Any, str]:
    m = {"domain": "vessel_data", "dataset": "positions", "metric": "records", "agg": "count"}
    p, _ = parser(*[json.dumps(m | said)] * 3, clock=clock and {"n": 0, "unit": "none"} | clock)
    out = p.parse(q, store.index)
    assert out.meaning is not None and out.unmet == []
    lang = "ar" if any("\u0600" <= c <= "\u06ff" for c in q) else "en"
    return out.meaning, write(run(out.meaning, store, out.known), store, lang)


@pytest.mark.parametrize(
    ("q", "clock", "n", "said"),
    [
        ("How many reports today?", {"words": "today", "when": "today"}, 3, "today (2026-11-23)"),
        ("كم بلاغًا اليوم؟", {"words": "اليوم", "when": "today"}, 3, "اليوم (2026-11-23)"),
        ("reports yesterday", {"words": "yesterday", "when": "yesterday"}, 3, "yesterday (2026-11"),
        ("reports since yesterday", {"words": "since yesterday", "when": "since_yesterday"}, 6,
         "since yesterday (2026-11-22 – 2026-11-23)"),
        ("reports this month", {"words": "this month", "when": "this_month"}, 8, "this month"),
        ("reports in the last 24 hours",
         {"words": "last 24 hours", "when": "last", "n": 24, "unit": "hour"}, 5,
         "since 2026-11-22 10:30"),
        ("بلاغات آخر ٢٤ ساعة", {"words": "آخر ٢٤ ساعة", "when": "last", "n": 24, "unit": "hour"}, 5,
         "منذ 2026-11-22 10:30"),
        ("reports in the last two weeks",
         {"words": "last two weeks", "when": "last", "n": 2, "unit": "week"}, 8, "14 days"),
        # quoted words that are not there, or another number: no limit is made up
        ("How many reports?", {"words": "today", "when": "today"}, 8, ""),
        ("How many reports per day on average?", None, 8, ""),
    ],
)  # fmt: skip
def test_limits(store: Store, q: str, clock: dict[str, Any] | None, n: int, said: str) -> None:
    _, text = ask(store, q, clock)
    head = re.sub(r"\d{4}-\d\d-\d\d", "", text.splitlines()[0])
    assert re.search(rf"(?<!\d){n}(?!\d)", head) and said in text


def test_the_position_reports_decide_what_today_is(store: Store) -> None:
    assert store.until == NOW
    m, text = ask(store, "How many events today?", {"words": "today", "when": "today"},
                  dataset="events")  # fmt: skip
    assert m.date_from == m.date_to == "2026-11-23" and " 1 " in text


def test_a_date_that_the_model_made_up_for_today_is_replaced(store: Store) -> None:
    m, _ = ask(store, "How many reports today?", {"words": "today", "when": "today"},
               date_from="2024-05-01", date_to="2024-05-01")  # fmt: skip
    assert (m.date_from, m.date_to) == ("2026-11-23", "2026-11-23")


def test_now_limits_nothing_and_a_written_date_is_never_overruled(store: Store) -> None:
    m, _ = ask(store, "Where is ALIA now?", {"words": "now", "when": "now"},
               vessels=["ALIA"], metric="position", agg="max")  # fmt: skip
    assert m.clock == "now" and not (m.date_from or m.last_days)
    m, _ = ask(store, "Reports on 2026-11-22, as of today", {"words": "today", "when": "today"},
               date_from="2026-11-22", date_to="2026-11-22")  # fmt: skip
    assert m.date_from == "2026-11-22" and m.clock == ""


def test_the_line_on_how_new_the_data_is(store: Store) -> None:
    m, _ = ask(store, "How many reports?", None)
    assert freshness(m, store, "en") == "Data up to 2026-11-23 10:30 (UTC)."
    assert freshness(m, store, "ar") == "البيانات حتى 2026-11-23 10:30 (UTC)."
    m.clock = "today"
    assert 'counts as "now" and "today"' in freshness(m, store, "en")
    assert "«الآن»" in freshness(m, store, "ar")
    assert "delivery is late" in freshness(m, store, "en", late=True)
    assert "تأخر" in freshness(m, store, "ar", late=True)


def test_the_line_names_the_newest_time_of_the_table_that_was_used(store: Store) -> None:
    m, text = ask(store, "How many events?", None, dataset="events")
    assert " 3 " in text
    assert freshness(m, store, "en") == "Data up to 2026-12-13 01:00 (UTC)."
    assert freshness(m, store, "ar") == "البيانات حتى 2026-12-13 01:00 (UTC)."
    m, text = ask(store, "How many events today?", {"words": "today", "when": "today"},
                  dataset="events")  # fmt: skip
    assert " 1 " in text  # "today" is still the day of the newest position report
    said = freshness(m, store, "en")
    assert "Data up to 2026-12-13 01:00" in said and "count as 2026-11-23 10:30" in said
    assert "2026-11-23 10:30" in freshness(m, store, "ar")
    # a table without any time falls back to the position reports
    m, _ = ask(store, "How many tracked ships?", None, dataset="tracked", metric="vessels")
    assert freshness(m, store, "en") == "Data up to 2026-11-23 10:30 (UTC)."


def test_two_parts_from_two_tables_each_say_how_new_they_are() -> None:
    from app.generation.answer_types import Answer
    from app.generation.finish import merge_answers

    def part(text: str, fresh: str) -> Answer:
        return Answer("q", "q", "en", "sql", text, False, [], [], sql=text, freshness=fresh)

    two = merge_answers("q", "en", ["a", "b"], [part("1", "Data up to A."), part("2", "Data up to B.")], {})  # fmt: skip  # noqa: E501
    assert two.freshness == "" and two.text.index("up to A") < two.text.index("**b**")
    assert two.text.endswith("Data up to B.")
    one = merge_answers("q", "en", ["a", "b"], [part("1", "Data up to A."), part("2", "Data up to A.")], {})  # fmt: skip  # noqa: E501
    assert one.freshness == "Data up to A." and "up to" not in one.text


def test_words_that_name_the_time_are_no_place(store: Store) -> None:
    from app.understanding.names import Spoken

    p, _ = parser(clock={"words": "امبارح", "when": "yesterday", "n": 0, "unit": "none"})
    q = "كام بلاغ وصل امبارح من صلالة؟"
    from app.understanding.slots import extract

    slots = extract(q)
    names = [Spoken("وصل امبارح", "Salalah"), Spoken("ليماسول", "Limassol")]
    p._evidence(q, slots, store.index.link(slots), names, store.index)
    assert [x.words for x in names] == ["ليماسول"]
    # two consonants: the model must agree that the word is the place
    p, _ = parser(stated=('"صلالة" is the name of the place Salalah',))
    names = [Spoken("وصل", "Salalah"), Spoken("صلالة", "Salalah")]
    p._evidence(q, slots, store.index.link(slots), names, store.index)
    assert [x.words for x in names] == ["صلالة"]


def test_where_is_it_now_is_the_last_position(store: Store) -> None:
    refused = json.dumps({"domain": "vessel_data", "not_stored": "now", "vessels": ["ALIA"]})
    said = {"domain": "vessel_data", "dataset": "positions", "metric": "position", "agg": "max",
            "vessels": ["ALIA"]}  # fmt: skip
    now = {"words": "now", "when": "now", "n": 0, "unit": "none"}
    p, calls = parser(refused, json.dumps(said), clock=now, stored="no", fact="now",
                      asks={"kind": "not stored", "get": "Where is"})  # fmt: skip
    calls_of = p.complete

    def complete(t: Any, values: dict[str, str]) -> str | None:
        if t.name == "asks" and "now" not in values["question"]:
            return json.dumps({"kind": "value", "get": "Where", "ships": "unsaid"})
        return calls_of(t, values)

    p.complete = complete
    out = p.parse("Where is ALIA now?", store.index)
    assert out.meaning is not None and out.meaning.metric == "position"
    assert out.meaning.clock == "now" and "now" not in calls[-1]["question"]
    text = write(run(out.meaning, store, out.known), store, "en")
    assert "last recorded position" in text and "2026-11-23 10:30" in text


def test_today_or_each_day_is_asked(store: Store) -> None:
    said = {"domain": "vessel_data", "metric": "records", "agg": "count"}
    p, _ = parser(json.dumps(said | {"group_by": "day"}), json.dumps(said),
                  clock={"words": "في اليوم", "when": "today", "n": 0, "unit": "none"})  # fmt: skip
    # also when the second reading leaves one of the two out
    assert p.parse("كم بلاغًا في اليوم؟", store.index).unmet == ["today or for each day"]


@pytest.mark.parametrize("q", ["How many events yesterday?", "كم حدثًا أمس؟"])
def test_one_day_is_not_split_by_day(store: Store, q: str) -> None:
    said = {"domain": "vessel_data", "metric": "records", "agg": "count", "group_by": "day"}
    word = "yesterday" if "yesterday" in q else "أمس"
    p, _ = parser(*[json.dumps(said)] * 3,
                  clock={"words": word, "when": "yesterday", "n": 0, "unit": "none"})  # fmt: skip
    out = p.parse(q, store.index)
    assert out.meaning is not None and not out.unmet
    assert (out.meaning.group_by, out.meaning.date_from) == (None, "2026-11-22")


def test_a_date_with_a_clock_time_is_readable() -> None:
    from app.understanding.meaning import Meaning

    m = Meaning(domain="vessel_data", date_from="2023-10-15T14:00:00", date_to="2023-10-15 18:00")
    assert (m.date_from, m.date_to) == ("2023-10-15", "2023-10-15")


@pytest.mark.parametrize(
    ("q", "words", "n"),
    [
        ("How often was ALIA silent for longer than 6 hours?", "longer than 6 hours", 6),
        ("ALIA سكتت كام مرة لمدة تزيد على 6 ساعات؟", "تزيد على 6 ساعات", 6),
    ],
)
def test_the_length_of_a_gap_is_not_the_last_hours(
    store: Store, q: str, words: str, n: int
) -> None:
    gap = {"from": words, "field": "gap_hours", "op": ">", "value": str(n)}
    m, _ = ask(store, q, {"words": words, "when": "last", "n": n, "unit": "hour"},
               metric="gap", vessels=["ALIA"], filters=[gap])  # fmt: skip
    assert m.hours is None and not m.clock
    assert [(c.field, c.value) for c in m.filters] == [("gap_hours", "6")]


def test_a_gap_length_and_the_last_hours_can_both_be_said(store: Store) -> None:
    gap = {"from": "longer than 6 hours", "field": "gap_hours", "op": ">", "value": "6"}
    m, _ = ask(store, "ALIA gaps longer than 6 hours in the last 48 hours",
               {"words": "in the last 48 hours", "when": "last", "n": 48, "unit": "hour"},
               metric="gap", vessels=["ALIA"], filters=[gap])  # fmt: skip
    assert m.hours == 48 and [c.value for c in m.filters] == ["6"]
