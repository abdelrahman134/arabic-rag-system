"""A SQL answer must come from a table of the dataset the question names."""

from __future__ import annotations

from app.generation.pipeline import _sql_family_ok


def test_sql_family_guard_rejects_unrelated_tables() -> None:
    assert not _sql_family_ok(
        "How many news records are in the original SSB system?",
        "main/upload/abc",
        "TARANIS_DOCUMENTATION_EN.md",
    )
    assert _sql_family_ok(
        "How many news records are in the original SSB system?",
        "ssb:obs:news:1",
        "obs_news_1.md",
    )
    assert _sql_family_ok(
        "How many AIS fixes are recorded for MSC LEA II?",
        "ssb:table:fixes",
        "fixes.csv",
    )
    assert not _sql_family_ok(
        "How many AIS fixes are recorded for MSC LEA II?",
        "ssb:table:ship-sightings",
        "ship-sightings.csv",
    )
    assert _sql_family_ok("What is the total tonnage?", "any", "any.csv")  # no family named
