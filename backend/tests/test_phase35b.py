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
        ({"vessels": ["AMAL 7"], "not_stored": "owner"}, OWNER, "no", "owner"),  # all say it
        ({"vessels": ["AMAL 7"], "not_stored": "owner"}, OWNER, "?", "owner"),  # no third answer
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
                {"vessels": ["LINA MARINE"], "not_stored": "owner"}, asks=OWNER, stored="no")  # fmt: skip  # noqa: E501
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
        r, _ = read("Average speed zxcv of the other ships for each type?", raw, asks=asks,
                    per='{"words":"","per":"nothing"}')  # fmt: skip
        assert r.meaning.group_by == want


def test_a_split_without_its_words_is_looked_at_once_more() -> None:
    raw = {"dataset": "contacts", "metric": "speed", "agg": "avg", "group_by": "ship_type"}
    asks = {"split": "of the other ships", "per": "flag"}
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


# ---- after the final run of Phase 35b
def test_a_split_that_both_readings_found_stays() -> None:
    raw = {"dataset": "contacts", "metric": "records", "agg": "count", "group_by": "destination"}
    asks = {"get": "كام واحدة", "kind": "ships", "split": "لكل مرسى", "per": "destination"}
    r, _ = read("السفن الأخرى zxcv كام واحدة لكل مرسى؟", raw, asks=asks,
                per='{"words":"","per":"nothing"}')  # fmt: skip
    assert r.meaning.group_by == "destination"


def test_a_split_quoted_in_the_other_language_counts_when_its_column_is_named() -> None:
    raw = {"dataset": "sightings", "metric": "records", "agg": "count"}
    asks = {"get": "كم مشاهدة", "kind": "rows", "split": "per navy", "per": "navy"}
    r, _ = read("كم مشاهدة zxcv لكل بحرية؟", raw, asks=asks,
                per='{"words":"","per":"nothing"}')  # fmt: skip
    assert r.meaning.group_by == "navy"


def test_severities_added_later_do_not_split_two_ships() -> None:
    raw = {"dataset": "events", "metric": "records", "agg": "count", "group_by": "severity",
           "vessels": ["AMAL 7", "PEARL KARIM"]}  # fmt: skip
    q = "كام حدث تحذير أو حرج zxcv لكل من AMAL 7 و PEARL KARIM؟"
    r, _ = read(q, raw, asks={"get": "كام حدث", "kind": "rows", "per": "nothing"})
    assert r.meaning.group_by is None and r.meaning.compare and len(r.meaning.filters) == 2


def test_different_destinations_are_not_ships() -> None:
    raw = {"dataset": "tracked", "metric": "all_vessels", "agg": "different",
           "filters": [flt("ship_type", "Bulk Carrier", "bulk carriers")],
           "group_by": "destination"}  # fmt: skip
    asks = {"get": "different destinations", "kind": "place", "per": "nothing"}
    q = "How many different destinations zxcv do the tracked bulk carriers have?"
    r, _ = read(q, raw, asks=asks, per='{"words":"","per":"nothing"}')
    assert (r.meaning.metric, r.meaning.agg, r.meaning.group_by) == (
        "destination", "different", None)  # fmt: skip


def test_an_unused_number_with_its_unit_is_a_limit() -> None:
    raw = {"dataset": "positions", "metric": "records", "agg": "count", "vessels": ["AMAL 7"]}
    asks = {"get": "كام تقرير", "kind": "rows", "per": "nothing"}
    q = "كام تقرير zxcv لـ AMAL 7 كانت سرعته فوق 9 عقدة؟"
    r, calls = read(q, raw, asks=asks, stated=("speed more than 9 knots",))
    assert [(c.field, c.op, c.value) for c in r.meaning.filters] == [("speed", ">", "9")]
    assert len(calls) == 1 and not r.unmet
    r, _ = read(q, raw, raw, asks=asks)  # no direction confirmed: nothing is guessed
    assert not r.meaning.filters and r.unmet


@pytest.mark.parametrize(
    ("q", "said"),
    [("كم مشاهدة zxcv لسفن حربية؟", "سفن حربية"), ("How many warship sightings zxcv?", "warship")],
)
def test_warships_in_the_sightings_are_all_of_them(q: str, said: str) -> None:
    raw = {"dataset": "sightings", "metric": "records", "agg": "count",
           "filters": [flt("ship_type", "Warship", said)]}  # fmt: skip
    r, _ = read(q, raw, asks={"kind": "rows"}, stated=("vessel type = Warship",))
    assert not r.meaning.filters and not r.unmet


@pytest.mark.parametrize(
    ("fact", "want"), [("قبطان", "قبطان"), ("السبب", "السبب"), ("مهندس", "مين قبطان")]
)
def test_only_the_missing_fact_is_quoted(fact: str, want: str) -> None:
    raw = {"vessels": ["AMAL 7"], "not_stored": "مين قبطان"}
    asks = {"get": "مين قبطان", "kind": "not stored"}
    r, _ = read("مين قبطان AMAL 7 zxcv؟", raw, asks=asks, stored="no", fact=fact)
    assert r.meaning.not_stored == want


def test_two_ships_in_arabic(store: Store) -> None:
    flag = [{"field": "flag", "value": "Egypt"}]
    m: dict[str, Any] = {"dataset": "tracked", "metric": "records", "filters": flag}
    assert answer(store, "ar", agg="list", **m).startswith("سفينتان متتبعتان (")
    assert answer(store, "ar", agg="count", **m).startswith("العدد 2 (سفينتان متتبعتان)")


@pytest.mark.parametrize(("lang", "said"), [("en", "last observed speed is 14.70 knots"),
                                            ("ar", "آخر سرعة مرصودة لها: 14.70 عقدة")])  # fmt: skip
def test_a_ship_without_reports_has_its_last_observed_speed(
    store: Store, lang: str, said: str
) -> None:
    m = Meaning(domain="vessel_data", dataset="positions", metric="speed", agg="max",
                vessels=["OCEAN SPIRIT"]).canonical()  # fmt: skip
    out = run(m, store)
    text = write(out, store, lang)
    assert out.status == "last_seen" and out.meaning.dataset == "contacts" and said in text
    assert "2026-12-14" in text
    m.date_from = m.date_to = "2026-11-10"  # a period was asked: another speed is no answer
    assert run(m, store).status == "empty"


def test_a_warship_quoted_with_its_place_is_no_ship_name() -> None:
    raw = {"dataset": "sightings", "metric": "records", "agg": "count",
           "filters": [flt("ship", "Warship", "سفينة حربية في جيبوتي"),
                       flt("place", "Djibouti", "في جيبوتي")]}  # fmt: skip
    r, _ = read("كام مرة شوهدت سفينة حربية في جيبوتي zxcv؟", raw, asks={"kind": "rows"})
    assert r.meaning.dataset == "sightings" and "ship" not in {c.field for c in r.meaning.filters}


def test_different_rows_by_destination_are_different_destinations() -> None:
    m = Meaning(domain="vessel_data", dataset="tracked", metric="records", agg="different",
                group_by="destination").canonical()  # fmt: skip
    assert (m.metric, m.agg, m.group_by) == ("destination", "different", None)


def test_info_in_arabic_is_a_severity_when_the_model_agrees() -> None:
    raw = {"dataset": "events", "metric": "records", "agg": "count", "vessels": ["AMAL 7"]}
    q = "كم حدث معلومات أو حرج zxcv في AMAL 7؟"
    r, _ = read(q, raw, asks={"kind": "rows"}, stated=("severity = info",))
    assert sorted(c.value for c in r.meaning.filters) == ["critical", "info"]


def test_different_destinations_stay_when_a_group_was_read_too() -> None:
    q = "سفن الحاويات المتتبعة zxcv رايحة كام وجهة مختلفة؟"
    raw = {"dataset": "tracked", "metric": "records", "agg": "different",
           "group_by": "destination", "having": {"from": "سفن الحاويات",
                      "op": "=", "value": 1}}  # fmt: skip
    r, _ = read(q, raw, raw, asks={"get": q, "kind": "ships", "per": "nothing"},
                per='{"words":"","per":"nothing"}')  # fmt: skip
    assert (r.meaning.metric, r.meaning.agg, r.meaning.group_by) == (
        "destination", "different", None)  # fmt: skip


def test_info_read_as_an_event_type_moves_to_the_severity() -> None:
    raw = {"dataset": "events", "metric": "records", "agg": "count", "vessels": ["AMAL 7"],
           "filters": [flt("kind", "info", "kind")]}  # fmt: skip
    r, _ = read("كام حدث معلومات zxcv عند AMAL 7؟", raw, asks={"kind": "rows"})
    assert [(c.field, c.value) for c in r.meaning.filters] == [("severity", "info")]


@pytest.mark.parametrize(
    ("q", "field", "said"),
    [
        ("أعطني معلومات عن أحداث السفينة AMAL 7 zxcv", "severity", "معلومات"),
        ("أعطني معلومات عن أحداث السفينة AMAL 7 zxcv", "kind", "معلومات"),
        ("Give me info on the events of AMAL 7 zxcv", "severity", "info"),
    ],
)
def test_information_about_is_no_event_level(q: str, field: str, said: str) -> None:
    raw = {"dataset": "events", "metric": "records", "agg": "list", "vessels": ["AMAL 7"],
           "filters": [flt(field, "info", said)]}  # fmt: skip
    r, _ = read(q, raw, asks={"kind": "rows"})
    assert r.meaning.filters == []


@pytest.mark.parametrize("words", ["بدرجة معلومات", "بمستوى معلومات", "بمستوى المعلومات"])
def test_the_level_said_as_a_level_is_used(words: str) -> None:
    raw = {"dataset": "events", "metric": "records", "agg": "count", "vessels": ["AMAL 7"]}
    r, _ = read(f"كم حدثًا {words} zxcv للسفينة AMAL 7؟", raw, asks={"kind": "rows"})
    assert [(c.field, c.value) for c in r.meaning.filters] == [("severity", "info")]


# ---- after the final run of Phase 36: a check does not overrule a correct first reading alone
@pytest.mark.parametrize(
    ("said", "tie", "want"),
    [
        # the split is quoted and names the column of the first reading: no further question
        ("by class of ship type", '{"words":"","per":"nothing"}', "ship_type"),
        # not quoted: one more check decides
        ("", '{"words":"each type","per":"ship_type"}', "ship_type"),
        ("", '{"words":"","per":"nothing"}', None),
        ("", "", "ship_type"),  # no usable third answer: the first reading stays
        ("", '{"words":"for each class","per":"ship_type"}', "ship_type"),  # a wrong quote
        ("", '{"words":"among the other ships","per":"flag"}', None),  # three different answers
    ],
)
def test_nothing_alone_does_not_remove_a_split(said: str, tie: str, want: str | None) -> None:
    raw = {"dataset": "contacts", "metric": "speed", "agg": "avg", "group_by": "ship_type"}
    q = "Average speed zxcv of the other ships by class of ship type, each type?"
    r, _ = read(q, raw, asks={"split": said, "per": "nothing"}, per=tie)
    assert r.meaning.group_by == want


def test_the_ship_with_the_most_keeps_its_split() -> None:
    raw = {"dataset": "events", "metric": "records", "agg": "count", "group_by": "vessel",
           "order": "desc", "limit": 1}  # fmt: skip
    r, _ = read("أنهي مركب zxcv سجلت أحداث أكتر؟", raw, asks={"kind": "value", "per": "nothing"},
                per='{"words":"أنهي مركب","per":"vessel"}')  # fmt: skip
    assert (r.meaning.group_by, r.meaning.limit) == ("vessel", 1)


COUNT = {"metric": "records", "agg": "count"}


@pytest.mark.parametrize(
    ("q", "raw", "asks", "fact"),
    [
        # a column, also when the lookup says no
        ("ما الغاطس zxcv للسفينة AMAL 7؟", {"dataset": "tracked", "metric": "draught"},
         {"get": "ما الغاطس", "kind": "not stored"}, "الغاطس"),
        # the rows of the table with one of its values
        ("How many warning events zxcv has AMAL 7?",
         COUNT | {"dataset": "events", "filters": [flt("severity", "warning", "warning")]},
         {"get": "warning events", "kind": "value"}, "warning events"),
        # the name of the table
        ("How many military AIS contacts zxcv?", COUNT | {"dataset": "military"},
         {"get": "military AIS contacts", "kind": "value"}, "military AIS contacts"),
        # a value that the reading uses
        ("How many destroyers zxcv?",
         COUNT | {"dataset": "sightings",
                  "filters": [flt("vessel_type", "Destroyer", "destroyers")]},
         {"get": "destroyers", "kind": "value"}, "destroyers"),
    ],
)  # fmt: skip
def test_what_the_tables_hold_is_never_called_not_recorded(
    q: str, raw: dict[str, Any], asks: Any, fact: str
) -> None:
    r, _ = read(q, raw, raw, asks=asks, stored="no", fact=fact)
    assert not r.meaning.not_stored and r.meaning.dataset == raw["dataset"]


def test_goods_on_board_are_not_the_ship_type_cargo() -> None:
    raw = COUNT | {"dataset": "tracked", "vessels": ["AMAL 7"],
                   "filters": [flt("ship_type", "General Cargo", "cargo")]}  # fmt: skip
    r, _ = read("What cargo zxcv does AMAL 7 carry?", raw,
                asks={"get": "cargo", "kind": "not stored"}, stored="no", fact="cargo")  # fmt: skip
    assert r.meaning.not_stored == "cargo"


def test_the_name_of_the_captain_is_not_the_name_of_the_ship() -> None:
    r, _ = read("What is the captain's name zxcv on AMAL 7?", {"metric": "name", "vessels": ["AMAL 7"]},  # noqa: E501
                asks={"get": "captain's name", "kind": "not stored"}, stored="no", fact="name")  # fmt: skip  # noqa: E501
    assert r.meaning.not_stored == "captain's name"


def test_read_twice_as_not_stored_is_not_stored() -> None:
    raw = {"vessels": ["AMAL 7"], "not_stored": "owner"}
    r, calls = read("Who is the owner zxcv of AMAL 7?", raw, raw, asks=OWNER, stored="yes")
    assert r.meaning.not_stored == "owner" and len(calls) == 2


@pytest.mark.parametrize(
    ("lang", "said"), [("en", "different destinations"), ("ar", "وجهات مختلفة")]
)
def test_a_list_by_destination_says_how_many_there_are(store: Store, lang: str, said: str) -> None:
    m = Meaning(domain="vessel_data", dataset="tracked", group_by="destination").canonical()
    out = run(m, store)
    first = write(out, store, lang).splitlines()[0]
    assert said in first and str(len(out.rows)) in first


def test_a_count_with_its_own_condition_is_not_overruled_by_one_check() -> None:
    raw = COUNT | {"dataset": "sightings",
                   "filters": [flt("vessel_type", "Frigate", "فرقاطات")]}  # fmt: skip
    r, _ = read("ظهرت فرقاطات zxcv كام مرة؟", raw, asks={"get": "ظهرت كام مرة", "kind": "value"},
                stored="no", fact="ظهرت")  # fmt: skip
    assert not r.meaning.not_stored and len(r.meaning.filters) == 1


def test_a_split_by_the_only_type_asked_for_is_one_number() -> None:
    raw = COUNT | {"dataset": "sightings", "group_by": "vessel_type",
                   "filters": [flt("vessel_type", "Frigate", "frigates")]}  # fmt: skip
    r, _ = read("How often zxcv were frigates seen?", raw, asks={"kind": "rows", "per": "nothing"})
    assert r.meaning.group_by is None and len(r.meaning.filters) == 1
