"""Register questions and the behaviours the removed regex router used to guarantee."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.ssb.identity import Inventory
from app.ssb.inventory import assemble, extract_observation, observe
from app.understanding import register
from app.understanding.answer import write
from app.understanding.execute import run
from app.understanding.meaning import Meaning
from app.understanding.parser import check
from app.understanding.slots import extract
from app.understanding.store import store_from_rows
from eval.ssb.synthetic.build_examples import fixture_index
from eval.ssb.synthetic.generate import build

ENTRIES = [
    {
        "dataset_id": n,
        "ingestion_status": st,
        "ingested_count": 5 if st == "ingested" else 0,
        "available_count": 9,
    }
    for n, st in (("vessels/tracked", "ingested"), ("observations/gps", "not_ingested"))
]


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch) -> Any:
    inv = Inventory()
    for t, name in (("vessels", "tracked-vessels"), ("ais_contacts", "ais-contacts")):
        for r in build()[t]:
            o = extract_observation(
                {
                    "dataset": name,
                    "row": r,
                    "record_id": r["mmsi"],
                    "file_name": f"{name}.csv",
                    "version_id": "v",
                    "document_id": "d",
                    "document_key": name,
                    "sheet": None,
                    "table": name,
                }
            )
            if o is not None:
                observe(inv, o)
    state = SimpleNamespace(inv=assemble(inv), entries=ENTRIES)
    monkeypatch.setattr(register.inventory, "build_inventory", lambda *_: state.inv)
    monkeypatch.setattr(register, "dataset_inventory", lambda *_: state.entries)

    def _ask(lang: str = "en", **m: Any) -> register.RegisterAnswer:
        meaning = Meaning(domain="vessel_data", **m).canonical()
        return register.answer(meaning, lang, None, [1], None)  # type: ignore[arg-type]

    _ask.state = state  # type: ignore[attr-defined]
    return _ask


@pytest.mark.parametrize("lang", ["en", "ar"])
@pytest.mark.parametrize("metric", list(register.REGISTER))
def test_every_register_metric_has_an_answer_and_a_label(ask: Any, metric: str, lang: str) -> None:
    v = ["GULF FALCON"] if metric in register.NEEDS_VESSEL else []
    a = ask(lang, metric=metric, vessels=v)
    assert a.text.endswith("[1]") and a.sql
    m = Meaning(domain="vessel_data", metric=metric, vessels=v)
    assert register.label(m, lang)


def test_pages_and_counts(ask: Any) -> None:
    names = {r["name"] for t in ("vessels", "ais_contacts") for r in build()[t] if r["name"]}
    assert f"{len({n.casefold() for n in names})}" in ask(metric="list_names").text
    assert "page 2" in ask(metric="list_names", page=2).text.lower()


def test_number_asks_for_records_name_asks_for_identity(ask: Any) -> None:
    assert (
        "Records containing 470220003" in ask(metric="source_records", vessels=["470220003"]).text
    )
    assert "Identity" in ask(metric="source_records", vessels=["GULF FALCON"]).text


def test_nothing_readable_gives_no_counts(ask: Any) -> None:
    ask.state.inv, ask.state.entries = Inventory(), [e | {"ingested_count": 0} for e in ENTRIES]
    for metric in ("list_mmsi", "datasets"):
        a = ask(metric=metric)
        assert a.text == "No vessel data is available to you here." and not a.sql


def test_datasets_say_what_is_not_loaded(ask: Any) -> None:
    assert "Not ingested (1): observations/gps" in ask(metric="datasets").text


def test_register_answers_never_drop_a_condition() -> None:
    s = extract("List the MMSI numbers with flag PA")
    m = Meaning(
        domain="vessel_data",
        metric="list_mmsi",
        filters=[{"field": "flag", "value": "PA"}],  # type: ignore[list-item]
    )
    assert check(m, s, fixture_index().link(s), fixture_index(), None)[2]


@pytest.mark.parametrize(
    ("question", "why"),
    [
        ("What is the speed of MMSI 12345678?", "9 digits"),
        ("ما سرعة السفينة ذات الرقم 1234568؟", "7 أرقام"),
    ],
)
def test_invalid_identifiers_are_never_a_vessel(question: str, why: str) -> None:
    index, s = fixture_index(), extract(question)
    m, known, _ = check(
        Meaning(domain="vessel_data", metric="speed"), s, index.link(s), index, None
    )
    with store_from_rows({"positions": build()["fixes"]}) as store:
        out = run(m, store, known)
        text = write(out, store, "ar" if "ما" in question else "en")
    assert out.status == "unknown_vessel" and why in text


def test_pairs_across_the_antimeridian() -> None:
    at = "2026-11-10T00:00:00Z"
    rows = [
        {"mmsi": "403330005", "at": at, "lat": 10.0, "lon": 179.999, "sog": 1, "cog": 1},
        {"mmsi": "470220003", "at": at, "lat": 10.0, "lon": -179.999, "sog": 1, "cog": 1},
    ]
    with store_from_rows({"positions": rows}) as store:
        out = run(Meaning(domain="vessel_data", metric="nearby").canonical(), store)
    assert len(out.rows) == 1 and out.rows[0]["km"] < 0.5


def test_one_router_only() -> None:
    """The word lists that used to choose the lane are gone and stay gone."""
    app = Path(register.__file__).parents[1]
    text = "\n".join(p.read_text(encoding="utf-8") for p in app.rglob("*.py"))
    for gone in ("_SSB_INTENT", "_SSB_QUESTION", "corpus_hint", "plan_deterministic", "def _route"):
        assert gone not in text, gone
