"""The seven error types of Phase 34b, each without a model: what the model wrote is given."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from typing import Any

import pytest

from app.generation.prompts import PromptTemplate
from app.understanding.answer import write
from app.understanding.examples import ExampleIndex
from app.understanding.execute import run
from app.understanding.meaning import Meaning
from app.understanding.parser import Parsed, Parser
from app.understanding.store import Store, store_from_rows
from eval.ssb.synthetic.generate import build

NAMES = {
    "fixes": "positions", "vessels": "tracked", "events": "events", "area_contacts": "contacts",
    "ais_contacts": "military", "sightings": "sightings", "screening": "screening",
}  # fmt: skip


@pytest.fixture(scope="module")
def store() -> Iterator[Store]:
    with store_from_rows({NAMES[k]: v for k, v in build().items() if k in NAMES}) as s:
        yield s


#: what a multilingual model puts next to each other
SAME = {"ليماسول": "Limassol", "ميرسين": "MERSIN", "البحرية اليونانية": "Hellenic Navy"}


class Embedder:
    name = "same"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.01] * 512
            v[sum(map(ord, SAME.get(t, t).lower())) % 512] = 1.0
            out.append(v)
        return out


def read(
    store: Store, question: str, *replies: dict[str, Any], included: str = "yes"
) -> tuple[Parsed, list[dict[str, str]]]:
    queue, calls = list(replies), []

    def complete(p: PromptTemplate, values: dict[str, str]) -> str | None:
        if p.name == "bound":
            return json.dumps({"included": included})
        if p.name == "clock":
            return json.dumps({"words": "", "when": "none", "n": 0, "unit": "none"})
        calls.append(values)
        return json.dumps({"domain": "vessel_data"} | queue.pop(0)) if queue else None

    return Parser(ExampleIndex(Embedder()), complete).parse(question, store.index), calls


def answer(store: Store, m: Meaning, lang: str = "en") -> str:
    return write(run(m, store), store, lang)


def test_days_are_counted_and_not_only_listed(store: Store) -> None:
    per_day = Meaning(
        domain="vessel_data", metric="active_days", group_by="day", vessels=["ZAYTUNA"]
    ).canonical()
    assert "on 4 different days" in answer(store, per_day).splitlines()[0]
    assert "في 4 أيام مختلفة" in answer(store, per_day, "ar").splitlines()[0]
    events = Meaning(
        domain="vessel_data", dataset="events", metric="active_days", vessels=["AMAL 7"]
    ).canonical()
    assert "9 different days" in answer(store, events) and "ositions" not in answer(store, events)


def test_the_name_of_a_column_as_its_value_means_each_of_them(store: Store) -> None:
    base = {"dataset": "military", "metric": "records", "agg": "count"}
    p, _ = read(
        store, "عدد جهات الاتصال العسكرية لكل بحرية من فضلك",
        base | {"filters": [{"field": "navy", "op": "=", "value": "البحرية"}]},
    )  # fmt: skip
    assert p.meaning and (p.meaning.group_by, p.meaning.filters) == ("navy", [])


def test_several_values_of_one_column_are_all_counted(store: Store) -> None:
    three = [{"field": "severity", "op": "=", "value": v} for v in ("critical", "warning", "info")]
    p, _ = read(
        store, "أحداث PEARL KARIM بحسب الخطورة لو سمحت",
        {"dataset": "events", "metric": "records", "agg": "count", "vessels": ["PEARL KARIM"],
         "filters": three},
    )  # fmt: skip
    assert p.meaning and p.meaning.group_by == "severity"
    text = answer(store, p.meaning)
    assert "warning | 8" in text and "critical | 7" in text and "info | 6" in text


def test_the_first_group_is_shown_with_the_others(store: Store) -> None:
    m = Meaning(
        domain="vessel_data", dataset="events", metric="records", group_by="severity",
        order="desc", limit=1, vessels=["CEDAR TRADER"],
    ).canonical()  # fmt: skip
    text = answer(store, m)
    assert "critical has the highest" in text and "info | 6" in text and "warning | 4" in text


@pytest.mark.parametrize(
    "question",
    ["أقصى سرعة سجلتها AMAL 7 شنو؟", "AMAL 7 شكثر أقصى سرعة سجلتها"],
)
def test_a_word_beside_a_name_is_not_part_of_it(store: Store, question: str) -> None:
    said = question.rstrip("؟").replace("أقصى سرعة سجلتها", "").strip()
    p, _ = read(store, question, {"metric": "speed", "agg": "max", "vessels": [said]})
    assert p.meaning and p.meaning.vessels == ["AMAL 7"]


@pytest.mark.parametrize("word", ["NOUR ALBAHR III", "AMAL 9"])
def test_another_ship_with_a_similar_name_stays_unknown(store: Store, word: str) -> None:
    raw = {"metric": "speed", "agg": "max", "vessels": [word]}
    p, _ = read(store, f"top speed of {word}?", raw)
    assert p.meaning and word in p.meaning.vessels


@pytest.mark.parametrize(
    ("question", "vessels"),
    [
        ("How many sightings around Limassol did we log?", ["Limassol"]),
        ("كم مشاهدة سجلنا قرب ليماسول؟", ["ليماسول"]),
        ("كم مشاهدة سجلنا قرب ليماسول؟", []),
    ],
)
def test_a_stored_place_is_a_place(store: Store, question: str, vessels: list[str]) -> None:
    raw = {"dataset": "sightings", "metric": "records", "agg": "count", "vessels": vessels}
    p, _ = read(store, question, raw)
    assert p.meaning and not p.unmet and p.meaning.vessels == []
    assert [(c.field, c.value.title()) for c in p.meaning.filters] == [("place", "Limassol")]


def test_an_arabic_spelling_in_a_filter_becomes_the_stored_name(store: Store) -> None:
    raw = {"dataset": "contacts", "metric": "records", "agg": "count",
           "filters": [{"field": "destination", "op": "=", "value": "ميرسين"}]}  # fmt: skip
    p, calls = read(store, "كم سفينة بالمنطقة رايحة ميرسين؟", raw)
    assert p.meaning and [c.value for c in p.meaning.filters] == ["MERSIN"]
    assert "MERSIN" in calls[0]["context"]  # the model was told what the word may stand for


@pytest.mark.parametrize(
    ("included", "op", "start"), [("no", ">", "2026-12-02"), ("yes", ">=", "2026-12-01")]
)
def test_after_leaves_the_named_year_or_day_out(
    store: Store, included: str, op: str, start: str
) -> None:
    year = {"dataset": "tracked", "metric": "records", "agg": "count",
            "filters": [{"field": "built", "op": ">=", "value": "2009"}]}  # fmt: skip
    p, _ = read(store, "كم سفينة اتبنت بعد 2009 عندنا؟", year, included=included)
    assert p.meaning and [c.op for c in p.meaning.filters] == [op]
    day = {"dataset": "events", "metric": "records", "agg": "count", "date_from": "2026-12-01"}
    p, _ = read(store, "events after 1 December 2026, how many did we log?", day, included=included)
    assert p.meaning and (p.meaning.date_from, p.meaning.date_to) == (start, None)


def test_both_named_vessels_are_shown(store: Store) -> None:
    m = Meaning(
        domain="vessel_data", metric="distance", vessels=["CEDAR TRADER", "ZAYTUNA"],
        order="desc", limit=1,
    ).canonical()  # fmt: skip
    text = answer(store, m)
    assert "454.59" in text and "41.00" in text


@pytest.mark.parametrize(
    ("question", "wrong", "right"),
    [
        ("How many area contacts are heading for Mersin?",
         ("contacts", "dest_is_egypt", "Mersin"), ("destination", "MERSIN")),
        ("Sightings of the Azure Coast Guard: count",
         ("sightings", "ship", "Azure Coast Guard"), ("navy", "Azure Coast Guard")),
    ],
)  # fmt: skip
def test_a_name_in_the_wrong_column_is_moved(
    store: Store, question: str, wrong: tuple[str, str, str], right: tuple[str, str]
) -> None:
    raw = {"dataset": wrong[0], "metric": "records", "agg": "count",
           "filters": [{"field": wrong[1], "op": "=", "value": wrong[2]}]}  # fmt: skip
    p, _ = read(store, question, raw)
    assert p.meaning and [(c.field, c.value) for c in p.meaning.filters] == [right]


def test_a_yes_or_no_column_takes_nothing_else(store: Store) -> None:
    raw = {"dataset": "contacts", "metric": "records", "agg": "count",
           "filters": [{"field": "dest_is_egypt", "op": "=", "value": "Atlantis"}]}  # fmt: skip
    p, _ = read(store, "How many area contacts sail for Atlantis?", raw)
    assert p.unmet


def test_a_grouped_count_states_the_total(store: Store) -> None:
    m = Meaning(
        domain="vessel_data", dataset="events", metric="records", agg="count",
        group_by="severity", vessels=["PEARL KARIM"],
    ).canonical()  # fmt: skip
    assert "21 in total" in answer(store, m) and "المجموع 21" in answer(store, m, "ar")


@pytest.mark.parametrize("value", ["yes", "no", "1", "0", "true", "نعم"])
def test_yes_and_no_are_accepted(store: Store, value: str) -> None:
    raw = {"dataset": "tracked", "metric": "records", "agg": "count",
           "filters": [{"field": "dest_is_egypt", "op": "=", "value": value}]}  # fmt: skip
    p, _ = read(store, "How many tracked vessels are bound for Egypt?", raw)
    assert p.meaning and not p.unmet


def test_the_type_column_has_one_name_per_table(store: Store) -> None:
    raw = {"dataset": "sightings", "metric": "records", "agg": "count", "group_by": "ship_type",
           "filters": [{"field": "place", "op": "=", "value": "Souda Bay"}]}  # fmt: skip
    p, _ = read(store, "Warships that people noticed around Souda Bay, how many?", raw)
    assert p.meaning and p.meaning.group_by == "vessel_type" and not p.unmet
    assert "17" in answer(store, p.meaning)


@pytest.mark.parametrize(
    ("question", "written", "name"),
    [
        ("ما هي فجوات السفينة أمل 7؟", "أمل 7", "AMAL 7"),
        ("كم نقطة AIS للسفينة أمل 17؟", "أمل 17", "AMAL 17"),
        ("كم نقطة AIS للسفينة أمل 7 شنو؟", "أمل 7 شنو", "AMAL 7"),
    ],
)
def test_the_number_of_an_arabic_name_is_not_the_name(
    store: Store, question: str, written: str, name: str
) -> None:
    raw = {"dataset": "positions", "metric": "records", "agg": "count", "vessels": [written]}
    p, _ = read(store, question, raw)
    assert p.meaning and name in answer(store, p.meaning) and not p.unmet
