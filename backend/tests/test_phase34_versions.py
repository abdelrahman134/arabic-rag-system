"""Document versions: newest by default, the old one when asked, both when needed."""

from __future__ import annotations

from collections import Counter
from types import SimpleNamespace
from typing import Any

import pytest

from app.generation import pipeline as gp
from app.generation.answer_types import SourceRef
from app.ingestion.versions import checked_effective_date, mark_superseded, version_note
from app.retrieval.search import permission_filter
from app.understanding.meaning import Meaning

TEXT = "سياسة الإجازات. تسري هذه السياسة اعتبارًا من ١ يناير ٢٠٢٦ على جميع الموظفين."


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ('{"effective_date": "2026-01-01", "quote": "اعتبارا من 1 يناير 2026"}', "2026-01-01"),
        ('{"effective_date": "2027-01-01", "quote": "اعتبارًا من ١ يناير ٢٠٢٦"}', None),
        ('{"effective_date": "2026-01-01", "quote": "valid from 1 January 2026"}', None),
        ('{"effective_date": null, "quote": null}', None),
        ("not json", None),
        (None, None),
    ],
)
def test_effective_date_must_be_quoted_from_the_text(reply: str | None, expected: Any) -> None:
    assert checked_effective_date(reply, TEXT) == expected


def test_old_version_remembers_its_successor() -> None:
    old = SimpleNamespace(enrichment={"summary": "s"})
    new = SimpleNamespace(id="n", version_no=2, enrichment={"effective_date": "2026-01-01"})
    mark_superseded(old, new)
    assert old.enrichment["summary"] == "s"
    assert old.enrichment["superseded_by"]["version_no"] == 2
    assert version_note("en", 1, None, 2, "2026-01-01") == (
        "version 1, replaced by version 2 from 2026-01-01"
    )


def test_every_version_filter_keeps_the_roles() -> None:
    for which, latest in (("latest", "True"), ("earlier", "False"), ("all", None)):
        f = str(permission_filter([2, 5], versions=which))
        assert "allowed_role_ids" in f and "[2, 5]" in f
        assert ("is_latest" in f) == (latest is not None)
        if latest:
            assert f"value={latest}" in f.split("allowed_role_ids")[0]


def test_meaning_keeps_the_version_only_for_documents() -> None:
    m = Meaning(domain="documents", version="earlier").canonical()
    assert m.version == "earlier"
    assert Meaning(domain="library", version="all").canonical().version == "latest"


class _Search:
    def __init__(self, found: set[str]) -> None:
        self.found, self.asked = found, []

    def search(self, q: str, roles: list[int], top_k: Any = None, versions: str = "latest") -> Any:
        self.asked.append(versions)
        return SimpleNamespace(
            not_found=versions not in self.found, candidates=[], sections=[], hits=[],
            translation=None, coverage=None,
        )  # fmt: skip


def _pipe(found: set[str], monkeypatch: Any) -> tuple[gp.QueryPipeline, _Search]:
    from app.core.settings import Settings

    r = _Search(found)
    p = gp.QueryPipeline(Settings(), r, None, None, llm=SimpleNamespace(model_label="x"))  # type: ignore[arg-type]
    p.stats = Counter()
    monkeypatch.setattr(p, "_mark_versions", lambda sources, lang: None)
    monkeypatch.setattr(
        p, "_generate", lambda q, s, lang, task, src, t, **k: gp.Answer(q, s, lang, task, "21 days [1].", False, [SourceRef(1, "section", "f", "v", "d", version="version 1")], [1])
    )
    return p, r


def test_earlier_version_is_searched_and_named(monkeypatch: Any) -> None:
    p, r = _pipe({"earlier", "latest"}, monkeypatch)
    a = p._versions("q", "q", "en", [1], {}, "earlier")
    assert r.asked == ["earlier"] and "from an earlier version: version 1" in a.text


def test_without_an_earlier_version_the_answer_says_so(monkeypatch: Any) -> None:
    p, r = _pipe({"latest"}, monkeypatch)
    a = p._versions("q", "q", "en", [1], {}, "earlier")
    assert r.asked == ["earlier", "latest"] and "no earlier version" in a.text


def test_all_versions(monkeypatch: Any) -> None:
    p, r = _pipe({"all"}, monkeypatch)
    p._versions("q", "q", "en", [1], {}, "all")
    assert r.asked == ["all"]


def test_verified_examples_show_the_version() -> None:
    """The model copies the examples: without the key in them it never asks for an old version."""
    from app.understanding.examples import load

    shown: dict[str, set[str]] = {}
    for e in load():
        shown.setdefault(e.group, set()).add(Meaning.model_validate(e.meaning).version)
    assert shown["x_doc_earlier"] == {"earlier"}
    assert shown["x_doc_versions"] == {"all"}
    # "under version 2" may name the version in force: searching only older ones would miss it
    assert shown["x_doc_version_no"] == {"all"}


def test_the_model_may_write_every_field_of_a_meaning() -> None:
    """Decoding is held to the schema: a field that is missing there can never be filled."""
    from app.understanding.meaning import json_schema

    allowed = json_schema()["properties"]
    not_from_the_model = {"compare", "area"}  # unused; coordinates are copied from the question
    assert set(Meaning.model_fields) - not_from_the_model == set(allowed)
    assert allowed["version"]["enum"] == ["earlier", "all"]
