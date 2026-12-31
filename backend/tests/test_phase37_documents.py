"""Phase 37: answers from ordinary documents. One group of tests for each finding."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.settings import Settings
from app.db.models import (
    Base,
    Chunk,
    ChunkKind,
    Document,
    DocumentVersion,
    Role,
    Unit,
    UnitType,
    VersionStatus,
)
from app.generation.context import _format_sources
from app.generation.document_lane import spans
from app.generation.document_plan import Title, nearest_titles, period
from app.generation.pipeline import QueryPipeline, SourceRef
from app.generation.table_sql import PermittedTable, SQLRejected, format_result, run_sql
from app.ingestion.chunking import chunk_unit
from app.ingestion.enrich import EnrichResult
from app.ingestion.stages.indexing import EnrichStage, may_be_searched
from app.ingestion.stages.tables import _names
from app.retrieval.search import Hit, Retriever, SearchResult, Section
from app.tables.extract import detect_tables
from app.tables.join import join_pages
from app.tables.store import write_tables
from tests.test_retrieval import _Embedder, _no_users, _point, _Reranker, qdrant_index

__all__ = ["qdrant_index"]


def _count(text: str) -> int:
    return len(text.split())


def _put(index: Any, name: str, n: int, corpus: str, **payload: Any) -> None:
    points = [_point(f"{name}{i} annual leave rule", [1], True) for i in range(n)]
    for p in points:
        p["payload"] |= {"corpus": corpus, **payload}
    index.upsert(points)


# ---------------------------------------------------------------- 1. places in the search
def test_ship_texts_take_no_place_of_documents(qdrant_index: Any) -> None:
    client, index = qdrant_index
    _put(index, "doc", 30, "main")
    _put(index, "ship", 30, "ssb")
    s = Settings()
    scores = {f"doc{i}": 0.9 for i in range(30)} | {f"ship{i}": 0.1 for i in range(30)}
    r = Retriever(s, client, _Embedder(), _Reranker(scores), _no_users, collection=index.alias)  # type: ignore[arg-type]
    names = [h.file_name for h in r.search("annual leave", [1], expand=False).candidates]
    assert sum(n.startswith("doc") for n in names) == s.retrieval.candidates


def test_ship_texts_are_searched_when_no_document_is_a_match(qdrant_index: Any) -> None:
    client, index = qdrant_index
    _put(index, "doc", 30, "main")
    _put(index, "ship", 30, "ssb")
    scores = {f"doc{i}": 0.05 for i in range(30)} | {f"ship{i}": 0.9 for i in range(30)}
    r = Retriever(
        Settings(), client, _Embedder(), _Reranker(scores), _no_users, collection=index.alias
    )  # type: ignore[arg-type]
    assert r.search("annual leave", [1], expand=False).hits[0].file_name.startswith("ship")


# ---------------------------------------------------------------- 2. sentences by meaning
WEDDING = "How many days of leave does company staff get for a wedding?"
FILLER = [
    f"Company staff leave days are recorded in ledger number {i} of the company." for i in range(12)
]
ANSWER = "A worker who gets married receives five days off."


def _meaning(texts: list[str]) -> list[float]:
    return [1.0 if "married" in t else 0.2 for t in texts]


def test_the_sentence_that_means_the_same_is_kept() -> None:
    src = SourceRef(
        1, "section", "hr.docx", "v", "d", text=" ".join([*FILLER[:6], ANSWER, *FILLER[6:]])
    )
    text, _ = _format_sources([src], 70, _count, query=WEDDING, score=_meaning)
    assert "five days off" in text


# ---------------------------------------------------------------- a small library
class _Llm:
    """Replies by prompt name; keeps what was sent."""

    model_label = "fake:model"

    def __init__(self, replies: dict[str, Any]) -> None:
        self.replies, self.sent = replies, []

    def complete(self, _s: Any, prompt: Any, values: dict[str, str], *_: Any, **__: Any) -> Any:
        self.sent.append((prompt.name, values))
        r = self.replies.get(prompt.name, "{}")
        text = r(values) if callable(r) else r
        return EnrichResult(text, "ok" if text else "failed", None if text else "down")

    def of(self, name: str) -> list[dict[str, str]]:
        return [v for n, v in self.sent if n == name]


class _Search:
    """Search over the passages of the library; honours roles, documents and corpus."""

    def __init__(self, passages: list[dict[str, Any]], score: Any) -> None:
        self.passages, self._score, self.asked = passages, score, []
        self.embedder = _Embedder()
        self.reranker = SimpleNamespace(score=lambda q, xs: [score(q, x) for x in xs])

    def search(self, query: str, roles: list[int], **kw: Any) -> SearchResult:
        self.asked.append((query, kw))
        wait = bool(kw.get("only_in_review"))
        hits = [
            Hit(
                str(uuid.uuid5(uuid.NAMESPACE_OID, p["text"])), p["doc"], p["version"], p["file"],
                p.get("page"), None, None, None, p["text"], "", None, p["roles"], 0.0,
                self._score(query, p["text"]), "en" if p["text"].isascii() else "ar",
            )
            for p in self.passages
            if set(p["roles"]) & set(roles) and p.get("review", False) == wait
            and p.get("old", False) in {"latest": (False,), "earlier": (True,)}.get(
                kw.get("versions", "latest"), (True, False))
            and (kw.get("documents") is None or p["doc"] in kw["documents"])
        ]  # fmt: skip
        least = kw.get("min_score", 0.02)
        found = sorted((h for h in hits if h.rerank_score >= least), key=lambda h: -h.rerank_score)
        found = found[: kw.get("top_k") or 6]
        sections = [Section(None, h.text, [h]) for h in found]
        return SearchResult(query, "en", None, hits, found, sections, not found)


STAFF, BOARD = 1, 2


class _Library:
    """An in-memory database with documents, and a pipeline over them."""

    def __init__(self) -> None:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        self.session: Callable[[], Session] = sessionmaker(engine, expire_on_commit=False)
        self.passages: list[dict[str, Any]] = []
        with self.session() as s:
            s.add_all([Role(id=STAFF, name="staff"), Role(id=BOARD, name="board")])
            s.commit()

    def add(
        self,
        title: str,
        file: str,
        pages: list[str],
        roles: tuple[int, ...] = (STAFF,),
        added: datetime | None = None,
        review: bool = False,
        key: str | None = None,
        enrichment: dict[str, Any] | None = None,
    ) -> str:
        with self.session() as s:
            d = Document(
                document_key=key or file, title=title, created_at=added or datetime.now(UTC)
            )
            d.roles = [s.get(Role, r) for r in roles]  # type: ignore[misc]
            v = DocumentVersion(
                document=d,
                version_no=1,
                file_name=file,
                file_type=file.rsplit(".", 1)[-1],
                sha256=uuid.uuid4().hex,
                size_bytes=1,
                storage_key=file,
                is_latest=True,
                unit_count=len(pages),
                enrichment=enrichment or {},
                status=VersionStatus.NEEDS_REVIEW if review else VersionStatus.READY,
            )
            s.add(v)
            s.flush()
            for i, text in enumerate(pages):
                u = Unit(version_id=v.id, ordinal=i, unit_type=UnitType.PAGE, page=i + 1)
                s.add(u)
                s.flush()
                s.add(
                    Chunk(
                        version_id=v.id,
                        unit_id=u.id,
                        kind=ChunkKind.PARENT,
                        ordinal=i,
                        text=text,
                        page=i + 1,
                        token_count=len(text.split()),
                    )
                )
            s.commit()
            doc, version = str(d.id), str(v.id)
        self.passages += [
            {
                "doc": doc,
                "version": version,
                "file": file,
                "page": i + 1,
                "text": x,
                "roles": roles,
                "review": review,
            }
            for i, x in enumerate(pages)
        ]
        return doc

    def pipe(self, score: Any = None, **replies: Any) -> tuple[QueryPipeline, _Llm, _Search]:
        def words(q: str, x: str) -> float:
            a, b = set(q.lower().strip("?").split()), set(x.lower().replace(".", "").split())
            return len(a & b) / len(a)

        llm, search = _Llm(replies), _Search(self.passages, score or words)
        p = QueryPipeline(Settings(), search, self.session, None, llm=llm)  # type: ignore[arg-type]
        return p, llm, search

    def ask(self, p: QueryPipeline, q: str, task: str, roles: tuple[int, ...] = (STAFF,)) -> Any:
        return p._documents(q, q, "en", list(roles), {}, task)


@pytest.fixture
def lib() -> _Library:
    return _Library()


def _plan(**kw: Any) -> str:
    return json.dumps({"task": "fact", "named": [], "whole": False, "sides": []} | kw)


# ---------------------------------------------------------------- 7. the named document
def _two_policies(lib: _Library, roles: tuple[int, ...] = (STAFF,)) -> tuple[str, str]:
    a = lib.add("Leave Policy", "leave.pdf", ["Annual leave is 30 days."])
    b = lib.add(
        "Travel Policy", "travel.pdf", ["Annual leave does not count for travel days."], roles
    )
    return a, b


def test_a_named_document_is_the_only_one_searched(lib: _Library) -> None:
    a, _ = _two_policies(lib)
    p, llm, search = lib.pipe(plan=_plan(named=[1]), answer_en="Annual leave is 30 days [1].")
    ans = lib.ask(p, "annual leave days in the leave policy?", "fact")
    assert not ans.not_found and [s.document_id for s in ans.sources] == [a]
    assert search.asked[-1][1]["documents"] == [a]
    assert "Leave Policy" in llm.of("plan")[0]["titles"]


def test_two_documents_fit_so_the_user_is_asked(lib: _Library) -> None:
    _two_policies(lib)
    p, llm, _ = lib.pipe(plan=_plan(named=[1, 2]))
    ans = lib.ask(p, "annual leave days in the policy?", "fact")
    assert ans.answer_state == "missing_input" and len(ans.choices) == 2
    assert "Leave Policy" in ans.text and "Travel Policy" in ans.text and not llm.of("answer_en")


def test_nothing_in_the_named_document_is_said_and_all_offered(lib: _Library) -> None:
    lib.add("Leave Policy", "leave.pdf", ["Annual leave is 30 days."])
    lib.add("Travel Policy", "travel.pdf", ["Hotel rate is 700 riyals."])
    p, _, _ = lib.pipe(plan=_plan(named=[1]))
    ans = lib.ask(p, "hotel rate in the leave-policy", "fact")
    assert ans.not_found and "Leave Policy" in ans.text and "travel.pdf" in ans.text
    assert ans.choices == ["In all documents: hotel rate in the leave-policy"]


def test_a_title_the_user_may_not_see_is_never_shown_to_the_model(lib: _Library) -> None:
    lib.add("Leave Policy", "leave.pdf", ["Annual leave is 30 days."])
    lib.add("Secret merger policy", "merger.pdf", ["Annual merger leave."], (BOARD,))
    p, llm, _ = lib.pipe(plan=_plan(named=[2]), answer_en="Annual leave is 30 days [1].")
    ans = lib.ask(p, "annual leave policy", "fact")
    assert "merger" not in str(llm.sent).lower() and "merger" not in ans.text.lower()


# ---------------------------------------------------------------- 3. comparisons
def test_each_side_is_searched_and_a_missing_one_is_named(lib: _Library) -> None:
    lib.add("Law 2003", "law2003.pdf", ["Maternity leave is 90 days."])
    lib.add("Law 2025", "law2025.pdf", ["Maternity leave is 120 days."])
    lib.add("Law 1981", "law1981.pdf", ["Working hours are eight."])
    sides = [{"about": "maternity leave days?", "document": n} for n in (1, 2, 3)]
    p, llm, search = lib.pipe(
        plan=_plan(task="compare", sides=sides),
        answer_en="| | 2003 | 2025 |\n|---|---|---|\n| Maternity | 90 days [2] | 120 days [1] |",
        completeness='{"complete": true}',
    )
    ans = lib.ask(p, "compare maternity leave in the laws of 1981, 2003 and 2025", "compare")
    given = llm.of("answer_en")[0]
    assert "90 days" in given["sources"] and "120 days" in given["sources"]
    assert sum(kw.get("top_k") == 5 for _, kw in search.asked) == 3
    assert "this side: maternity leave days (Law 1981)" in ans.text and ans.route == "compare"


def test_the_passages_of_a_chosen_document_are_shown_even_when_the_score_is_low(
    lib: _Library,
) -> None:
    """Other words or another language: the score is low, the document is still the right one."""
    lib.add("Law 2003", "law2003.pdf", ["Mothers stay home for ninety days."])
    lib.add("Law 2025", "law2025.pdf", ["Maternity leave is 120 days."])
    sides = [{"about": "maternity leave length", "document": n} for n in (1, 2)]
    p, llm, _ = lib.pipe(
        score=lambda q, x: 0.005 if "Mothers" in x else 0.9,
        plan=_plan(task="compare", sides=sides),
        answer_en="| 2003 | 2025 |\n|---|---|\n| ninety days [1] | 120 days [2] |",
        completeness='{"complete": true}',
    )
    lib.ask(p, "compare maternity leave in the laws of 2003 and 2025", "compare")
    assert "ninety days" in llm.of("answer_en")[0]["sources"]


def test_a_chosen_document_in_the_other_language_is_read_whatever_it_scores(lib: _Library) -> None:
    lib.add("Rope contract", "rope.pdf", ["Late delivery costs 1.5% a week."])
    lib.add("عقد الدهانات", "paint.pdf", ["غرامة التأخير 2% عن كل أسبوع."])
    sides = [{"about": "fine for late delivery", "document": n} for n in (1, 2)]
    p, llm, _ = lib.pipe(
        score=lambda q, x: 0.9 if "Late" in x else 0.0002,
        plan=_plan(task="compare", sides=sides),
        answer_en="| rope | paint |\n|---|---|\n| 1.5% [1] | 2% [2] |",
        completeness='{"complete": true}',
    )
    lib.ask(p, "compare the fine for late delivery in both contracts", "compare")
    assert "2%" in llm.of("answer_en")[0]["sources"]


def test_the_names_of_the_documents_do_not_fill_the_search_of_a_side(lib: _Library) -> None:
    """Every page of a law repeats its name and year; the page with the answer need not."""
    pages = [f"Constitution 2016 amended, part {i}." for i in range(6)]
    lib.add("Constitution 2016", "c2016.pdf", [*pages, "Court sessions are public."])
    lib.add("Constitution 2014", "c2014.pdf", ["Constitution 2014: court sessions are open."])

    def score(q: str, x: str) -> float:
        named = 0.5 * ("2016" in q) if "part" in x else 0.0
        return named + 0.1 * ("sessions" in q and "sessions" in x) or 0.002

    about = "court sessions in constitution 2014 and constitution 2016"
    p, llm, _ = lib.pipe(
        score=score,
        plan=_plan(task="compare", sides=[{"about": about, "document": n} for n in (1, 2)]),
        answer_en="| 2014 | 2016 |\n|---|---|\n| open [1] | public [2] |",
        completeness='{"complete": true}',
    )
    lib.ask(p, f"compare {about}", "compare")
    assert "Court sessions are public" in llm.of("answer_en")[0]["sources"]


# ---------------------------------------------------------------- 4. summaries
LONG = [f"Chapter {i}. " + f"subject{i} " * 700 for i in range(1, 13)]


def test_a_summary_reads_the_stored_summary_of_every_part(lib: _Library) -> None:
    parts = [
        {"unit": i, "page": i + 1, "summary": f"Chapter {i + 1} is about subject{i + 1}."}
        for i in range(12)
    ]
    lib.add("Handbook", "handbook.pdf", LONG, enrichment={"sections": parts})
    p, llm, _ = lib.pipe(plan=_plan(task="summary", named=[1], whole=True), answer_en="About [1].")
    ans = lib.ask(p, "summarise the handbook", "summary")
    given = llm.of("answer_en")[0]["sources"]
    assert all(f"subject{i}." in given for i in range(1, 13))
    assert "covers the whole document (pages 1-12)" in ans.text


def test_a_summary_without_stored_parts_says_what_it_did_not_read(lib: _Library) -> None:
    lib.add("Handbook", "handbook.pdf", LONG)
    p, _, _ = lib.pipe(plan=_plan(task="summary", named=[1], whole=True), answer_en="About [1].")
    ans = lib.ask(p, "summarise the handbook", "summary")
    assert "covers only pages" in ans.text and "of 12" in ans.text


# ---------------------------------------------------------------- 5. list all
def test_a_list_reads_every_matching_passage(lib: _Library) -> None:
    for i in range(20):
        lib.add(f"Rule {i}", f"rule{i}.pdf", [f"A worker may be dismissed for reason{i}."])
    p, llm, _ = lib.pipe(plan=_plan(task="list"), answer_en="1. reason0 [1]", completeness="{}")
    lib.ask(p, "dismissed for which reason", "list")
    given = " ".join(v["sources"] for v in llm.of("answer_en"))
    assert all(f"reason{i}." in given for i in range(20))


def test_a_list_too_long_to_read_says_so_and_joins_its_parts(lib: _Library) -> None:
    for i in range(40):
        lib.add(f"Rule {i}", f"r{i}.pdf", [f"Dismissed for reason{i}. " + f"detail{i} " * 900])
    p, llm, _ = lib.pipe(
        plan=_plan(task="list"),
        answer_en=lambda v: (
            "The reasons:\n1. always the same reason of dismissal [1]\n"
            f"2. own item {v['sources'][30:60]} [1]"
        ),
    )
    p.settings.answer_budget_seconds = 0
    ans = lib.ask(p, "dismissed for which reason", "list")
    assert len({v["sources"] for v in llm.of("answer_en")}) == p.settings.retrieval.list_max_calls
    assert ans.text.count("always the same reason") == 1 and "may be incomplete" in ans.text
    assert "\n4. " in ans.text and len({s.n for s in ans.sources}) == len(ans.sources)


# ---------------------------------------------------------------- 6. the library itself
def _library_reply(**kw: Any) -> str:
    base = {"want": "count", "type": "any", "about": "", "added": "any", "from": "", "to": "",
            "newest": False}  # fmt: skip
    return json.dumps(base | kw)


def test_files_are_counted_in_the_database_with_the_roles(lib: _Library) -> None:
    for i in range(14):
        lib.add(f"Contract {i}", f"c{i}.pdf", ["x"])
    lib.add("Board minutes", "minutes.pdf", ["x"], (BOARD,))
    lib.add("Budget", "budget.xlsx", ["x"])
    lib.add("Ship record", "ship.json", ["x"], key="ssb:record:1")
    p, llm, _ = lib.pipe(library=_library_reply())
    q = "how many documents are there?"
    assert "15 documents" in p._metadata(q, q, "en", [STAFF], {}).text
    assert "Board minutes" not in p._metadata(q, q, "en", [STAFF], {}).text
    assert "16 documents" in p._metadata(q, q, "en", [STAFF, BOARD], {}).text
    p, _, _ = lib.pipe(library=_library_reply(type="excel", want="list"))
    assert [s.file_name for s in p._metadata(q, q, "en", [STAFF], {}).sources] == ["budget.xlsx"]
    assert not llm.of("answer_en")


def test_files_are_filtered_by_the_day_they_were_added(lib: _Library) -> None:
    now = datetime.now(UTC)
    lib.add("Old", "old.pdf", ["x"], added=now - timedelta(days=400))
    lib.add("New", "new.pdf", ["x"], added=now)
    p, _, _ = lib.pipe(library=_library_reply(want="list", added="today"))
    ans = p._metadata("q", "q", "en", [STAFF], {})
    assert [s.file_name for s in ans.sources] == ["new.pdf"]


def test_periods() -> None:
    today = date(2026, 1, 15)
    assert period("last_month", "", "", today) == (date(2025, 12, 1), date(2025, 12, 31))
    assert period("dates", "2025-03-01", "", today) == (date(2025, 3, 1), None)
    assert period("any", "", "", today) == (None, None)
    assert spans([1, 2, 3, 7]) == "1-3, 7"


# ---------------------------------------------------------------- 9. files that wait for review
def test_a_file_in_review_is_mentioned_only_to_those_who_may_read_it(lib: _Library) -> None:
    lib.add("Leave Policy", "leave.pdf", ["Annual leave is 30 days."])
    lib.add("Scan", "scan.pdf", ["parking fee gate"], (BOARD,), review=True)
    p, _, _ = lib.pipe(plan=_plan())
    assert "scan.pdf" in lib.ask(p, "parking fee", "fact", (STAFF, BOARD)).text
    ans = lib.ask(p, "parking fee", "fact", (STAFF,))
    assert ans.not_found and "scan" not in ans.text.lower()


# ---------------------------------------------------------------- 8. tables over pages
def _tb(rows: list[list[str]], header_rows: int = 1, **kw: Any) -> dict[str, Any]:
    return {"kind": "table", "rows": rows, "header_rows": header_rows} | kw


PARTS = [["Part", "Stock", "Price (EGP)"], ["Pump", "4", "900"], ["Filter", "9", "35"]]


def test_a_table_keeps_its_header_on_the_next_page() -> None:
    foot = {"kind": "paragraph", "text": "Page 4"}
    a = [_tb([list(r) for r in PARTS]), foot]
    b = [_tb([["Hose", "35", "12"], ["Valve", "7", "40"]]), foot]  # the parser took a header here
    c = [_tb([list(PARTS[0]), ["Total", "55", "987"]])]  # the header is printed again
    [chain] = join_pages([(4, True, a), (5, True, b), (6, True, c)])
    assert [r[0] for r in chain.grid()] == ["Part", "Pump", "Filter", "Hose", "Valve", "Total"]
    unit = {"heading_path": None, "blocks": [b[0]]}
    assert (
        chunk_unit(unit, _count, target=50, overlap=0, parent_tokens=90)[0].text.count("Part") == 1
    )


@pytest.mark.parametrize(
    "second",
    [
        [_tb([["Month", "Cost", "Share"], ["May", "4", "9"]])],  # another header
        [_tb([["Hose", "35"], ["Valve", "7"]])],  # other columns
        [{"kind": "heading", "text": "Tools"}, _tb([["Hose", "35", "12"], ["Valve", "7", "40"]])],
        [_tb([["Hose", "35", "12"], ["Valve", "7", "40"]], bbox=[300, 50, 550, 90])],
    ],
)
def test_two_tables_stay_two(second: list[dict[str, Any]]) -> None:
    first = [_tb([list(r) for r in PARTS], bbox=[50, 600, 280, 780])]
    assert join_pages([(4, True, first), (5, True, second)]) == []
    assert join_pages([(4, True, first), (7, True, [_tb([["Hose", "35", "12"]])])]) == []


def test_an_empty_column_does_not_move_the_values() -> None:
    [t], _ = detect_tables([["Part", "", "Stock"], ["Pump", "", "4"], ["Hose", "", "35"]], 1)
    block = _tb([["Part", "", "Stock"], ["Pump", "", "4"], ["Hose", "", "35"]])
    block["tables"] = [_names("t", t, t.first_data_row)]
    text = chunk_unit({"blocks": [block]}, _count, target=50, overlap=0, parent_tokens=90)[0].text
    assert "Stock: 4" in text and "Stock: 35" in text


@pytest.fixture
def stock(tmp_path: Any) -> tuple[Any, list[PermittedTable]]:
    grid = [*PARTS, ["Hose", "35", "12"], ["Total", "48", "947"]]
    [t], _ = detect_tables(grid, 1)
    path = tmp_path / "t.duckdb"
    write_tables(path, [("u0_t1", t)])
    storage = SimpleNamespace(local_path=lambda _: path)
    return storage, [
        PermittedTable("t1", "u0_t1", str(uuid.uuid4()), "p.pdf", None, 4, "", total_rows=True)
    ]


def test_a_total_row_is_never_added_to_the_rows_it_sums(stock: Any) -> None:
    storage, tables = stock
    with pytest.raises(SQLRejected, match="total rows"):
        run_sql(storage, tables, 'SELECT sum("Stock") FROM "t1"', "How much stock?")


def test_the_rows_of_a_calculation_are_shown(stock: Any) -> None:
    storage, tables = stock
    sql = 'SELECT sum("Stock") AS n FROM "t1" WHERE NOT is_total_row AND "Price (EGP)" < 100'
    res = run_sql(storage, tables, sql, "stock of parts under 100?")
    text = format_result(res)
    assert res["rows"] == [(44,)] and "Rows used (2)" in text
    assert "Filter" in text and "Hose" in text and "Pump" not in text


def test_two_header_rows_units_and_merged_cells() -> None:
    grid = [
        ["Region", "2026", "2026"], ["Region", "Plan (EGP m)", "Actual (EGP m)"],
        ["North", "10", "9.5"], ["North", "12", "11"], ["Total", "22", "20.5"],
    ]  # fmt: skip
    [t], _ = detect_tables(grid)
    assert t.columns[:3] == ["Region", "2026 / Plan (EGP m)", "2026 / Actual (EGP m)"]
    assert [r[-1] for r in t.rows] == [False, False, True] and t.rows[1][0] == "North"


def test_a_part_without_a_summary_is_said(lib: _Library) -> None:
    parts = [
        {
            "unit": i,
            "page": i + 1,
            "page_to": i + 1,
            "summary": f"About subject{i}." if i != 4 else None,
        }
        for i in range(12)
    ]
    lib.add("Handbook", "handbook.pdf", LONG, enrichment={"sections": parts})
    p, _, _ = lib.pipe(plan=_plan(task="summary", named=[1], whole=True), answer_en="About [1].")
    assert (
        "covers only pages 1-4, 6-12 of 12" in lib.ask(p, "summarise the handbook", "summary").text
    )


@pytest.mark.parametrize(("pages", "sections"), [(2, 0), (12, 12), (100, 34)])
def test_the_import_summarises_every_part_of_a_long_document(
    lib: _Library, pages: int, sections: int
) -> None:
    doc = lib.add("Handbook", "h.pdf", [f"page{i} " + "x" * 5900 for i in range(pages)])
    seen: list[str] = []

    def complete(_s: Any, prompt: Any, values: dict[str, str], *_: Any) -> EnrichResult:
        seen.append(values["text"])
        return EnrichResult(f"summary of {values['text'][:8]}", "ok", None)

    with lib.session() as s:
        v = s.get(DocumentVersion, s.scalars(select(DocumentVersion.id)).one())
        chunks = list(s.scalars(select(Chunk).order_by(Chunk.ordinal)))
        ctx = SimpleNamespace(session=s, settings=Settings(), version=v, stats={})
        out = EnrichStage(SimpleNamespace(complete=complete))._sections(ctx, chunks, "H", "English")  # type: ignore[arg-type]
    assert doc and len(out) == sections
    covered = [p for x in out for p in range(x["page"], x["page_to"] + 1)]
    assert covered == list(range(1, pages + 1)) if sections else not seen


# ---------------------------------------------------------------- documents that disagree
def test_the_date_of_each_document_reaches_the_model(lib: _Library) -> None:
    for y, n in (("2003", 21), ("2025", 30)):
        lib.add(f"Law {y}", f"law{y}.pdf", [f"Annual leave is {n} days."],
                enrichment={"effective_date": f"{y}-09-01"})  # fmt: skip
    p, llm, _ = lib.pipe(answer_en="Annual leave is 30 days [1].")
    lib.ask(p, "annual leave days", "fact")
    given = llm.of("answer_en")[0]["sources"]
    assert "law2003.pdf — page 1 (in effect from 2003-09-01)" in given
    assert "law2025.pdf — page 1 (in effect from 2025-09-01)" in given


def test_the_right_title_is_offered_among_thousands() -> None:
    def title(i: int, name: str) -> Title:
        return Title(str(i), str(i), name, f"{i}.pdf", "pdf", date(2026, 1, 1))

    many = [title(i, f"Report number {i}") for i in range(3000)]
    many += [title(9001, "Chartering policy"), title(9002, "سياسة الإجازات")]
    calls: list[int] = []

    def embed(texts: list[str]) -> list[list[float]]:
        calls.append(len(texts))
        return [[1.0] for _ in texts]

    near = nearest_titles("what does the chatering polcy say about age?", many, embed, ["9002"])
    assert {"9001", "9002"} <= {t.document_id for t in near} and len(near) == 16
    assert calls[0] < 400


@pytest.mark.parametrize(
    ("first", "plan", "way"),
    [
        ("fact", {}, "_fact"),
        ("fact", {"task": "list"}, "_list"),
        ("list", {}, "_list"),
        ("fact", {"task": "summary", "whole": True}, "_summary"),
        ("list", {"task": "summary", "whole": True}, "_list"),
        ("summary", {"task": "fact"}, "_fact"),  # a summary of one subject, not of a document
        ("fact", {"task": "compare", "sides": [{"about": "a", "document": 0}] * 2}, "_compare"),
        ("table", {}, "_table_calc"),
        ("fact", {"task": "calculate"}, "_table_calc"),
        ("fact", None, "_fact"),
    ],
)
def test_two_readings_of_the_question_choose_the_way(
    lib: _Library, monkeypatch: pytest.MonkeyPatch, first: str, plan: Any, way: str
) -> None:
    lib.add("Leave Policy", "leave.pdf", ["Annual leave is 30 days."])
    p, _, _ = lib.pipe(plan=None if plan is None else _plan(**plan))
    taken: list[str] = []
    for name in ("_fact", "_list", "_summary", "_compare", "_table_calc"):

        def lane(*_: Any, name: str = name, **__: Any) -> Any:
            taken.append(name)
            return SimpleNamespace(not_found=False, route="summary")

        monkeypatch.setattr(p, name, lane)
    lib.ask(p, "annual leave", first)
    assert taken == [way]


# ---------------------------------------------------------------- step 5: ships and documents
def _chartering(
    lib: _Library, monkeypatch: pytest.MonkeyPatch, ships: str, domain: str = "vessel_data"
) -> tuple[Any, list[str]]:
    lib.add("Chartering policy", "charter.pdf", ["The age limit of a ship is 25 years."])
    plan = _plan(
        named=[1], rule="What is the age limit of a ship?", ships="Which ships break the age limit?"
    )
    p, _, _ = lib.pipe(
        plan=plan, apply_rule=json.dumps({"ships": ships}), answer_en="The limit is 25 years [1]."
    )
    asked: list[str] = []

    def understood(q: str, *_: Any, **__: Any) -> Any:
        asked.append(q)
        return SimpleNamespace(
            text="3 ships: A, B, C [1]", answer_state=None, meaning=SimpleNamespace(domain=domain),
            file={"file_name": "vessels.csv"}, sql="SELECT 1", visual=None, public={}, choices=[],
            timings_ms={}, freshness="Data up to 2026-12-01",
        )  # fmt: skip

    monkeypatch.setattr(p, "understanding", lambda: SimpleNamespace(ask=understood))
    return lib.ask(p, "Which ships break the age limit in the chartering policy?", "fact"), asked


def test_a_rule_is_read_first_and_then_applied_to_the_ships(
    lib: _Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    question = f"Which ships were built before {datetime.now(UTC).year - 25}?"
    ans, asked = _chartering(lib, monkeypatch, question)
    assert asked == [question]
    assert [s.file_name for s in ans.sources] == ["charter.pdf", "vessels.csv"]
    assert "25 years [1]" in ans.text and "A, B, C [2]" in ans.text and question in ans.text
    assert ans.freshness == "Data up to 2026-12-01"


@pytest.mark.parametrize("ships", ["Which ships were built before 1950?", ""])
def test_a_limit_that_the_rule_does_not_give_is_never_used(
    lib: _Library, monkeypatch: pytest.MonkeyPatch, ships: str
) -> None:
    ans, asked = _chartering(lib, monkeypatch, ships)
    assert not asked and "25 years [1]" in ans.text and "could not be turned into" in ans.text


def test_a_rewritten_question_that_is_not_about_ships_is_not_answered(
    lib: _Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    ans, _ = _chartering(lib, monkeypatch, "Which ships are older than 25 years?", "documents")
    assert "could not be turned into" in ans.text and "A, B, C" not in ans.text


def test_a_repeated_header_with_a_small_difference_is_still_the_header() -> None:
    def page(head: list[str], rows: list[list[str]]) -> list[dict[str, Any]]:
        return [{"kind": "table", "rows": [head, *rows], "header_rows": 1}]

    first = page(
        ["No", "Class", "Date Closed"],
        [["M-1", "Open", "2020-01-02"], ["M-2", "Shut", "2020-02-03"]],
    )
    second = page(["No", "Class", "Closed"], [["M-3", "Open", "2020-03-04"]])
    third = page(["Port", "Class", "Closed on"], [["Aden", "Open", "2020-03-04"]])
    chains = join_pages([(1, True, first), (2, True, second), (3, True, third)])
    assert len(chains) == 1 and len(chains[0].parts) == 2
    assert [r[0] for r in chains[0].grid()] == ["No", "M-1", "M-2", "M-3"]
    # broken letters of a text layer, only words in the table
    a = page(
        ["الوكالة", "التاري خ", "المكان", "مجموعة المشارك ين ن ال ر ئيسي"],
        [["أ", "ب", "ج", "د"], ["ه", "و", "ز", "ح"]],
    )
    b = page(
        ["الوكالة", "التاري خ", "المكان", "مجموعة المشارك ين ن ال ئيسي"], [["ط", "ي", "ك", "ل"]]
    )
    chains = join_pages([(1, True, a), (2, True, b)])
    assert [r[0] for r in chains[0].grid()] == ["الوكالة", "أ", "ه", "ط"]


EMPTY = {"quality": {"reasons": ["no text"], "signals": {"chars": 0}}}
UNSURE = {"quality": {"reasons": ["symbols inside words"], "signals": {"chars": 165}}}


@pytest.mark.parametrize(
    ("flagged", "total", "want"),
    [
        ([], 5, True),
        ([EMPTY, EMPTY], 36, True),  # a cover and a picture page hide nothing
        ([EMPTY, UNSURE], 36, True),  # misread pages are not in the index either (Phase 38)
        ([EMPTY] * 5, 10, False),  # much of the file could not be read
        ([{}], 4, True),
    ],
)
def test_an_unread_page_does_not_hide_the_document(
    flagged: list[dict[str, Any]], total: int, want: bool
) -> None:
    assert may_be_searched(flagged, total) is want


def test_a_title_chosen_by_mistake_is_dropped_when_the_evidence_is_elsewhere(lib: _Library) -> None:
    lib.add("Car Rules", "car.pdf", ["Cars are washed on Monday."])
    travel = lib.add("Business Travel Policy", "travel.pdf", ["Hotel rate is 700 riyals."])
    p, _, _ = lib.pipe(plan=_plan(named=[2]), answer_en="700 riyals [1].")  # 2: Car Rules
    ans = lib.ask(p, "hotel rate riyals in the business travel policy", "fact")
    assert not ans.not_found and [s.document_id for s in ans.sources] == [travel]


def test_two_sides_in_one_document_keep_their_own_names(lib: _Library) -> None:
    lib.add("Travel Policy", "travel.pdf", ["Hotel cap riyals 700.", "Meal cap riyals 90."])
    lib.add("Other", "other.pdf", ["Nothing here."])
    sides = [{"about": x, "document": 2} for x in ("hotel cap riyals", "meal cap riyals")]
    sides.append({"about": "zoo", "document": 1})
    p, llm, _ = lib.pipe(
        plan=_plan(task="compare", sides=sides),
        answer_en="| Hotel | Meal |\n|---|---|\n| 700 [1] | 90 [2] |",
        completeness='{"complete": true}',
    )
    ans = lib.ask(p, "compare the hotel cap and the meal cap", "compare")
    given = str(llm.of("answer_en")[0])
    assert "- hotel cap riyals:" in given and "- meal cap riyals:" in given
    assert "side: zoo (Other)" in ans.text


# ---------------------------------------------------------------- faults seen in the final run
def test_no_earlier_version_means_an_ordinary_document_question(lib: _Library) -> None:
    """Read as a question about versions: the summary was answered from two passages."""
    parts = [
        {"unit": i, "page": i + 1, "summary": f"Chapter {i + 1} is about subject{i + 1}."}
        for i in range(12)
    ]
    lib.add("Handbook 2019", "handbook.pdf", LONG, enrichment={"sections": parts})
    p, llm, _ = lib.pipe(plan=_plan(task="summary", named=[1], whole=True), answer_en="About [1].")
    q = "summarise the handbook of 2019"
    ans = p._versions(q, q, "en", [STAFF], {}, "earlier", "summary")
    given = llm.of("answer_en")[0]["sources"]
    assert "subject1." in given and "subject12." in given
    assert ans.text.startswith("About")


def test_an_empty_library_result_does_not_hide_the_named_document(lib: _Library) -> None:
    lib.add("Climate Report 2026", "climate.pdf", ["Risk is concentrated in Alpha and Beta."])
    lib.add("Other", "other.pdf", ["Nothing here."])
    p, _, _ = lib.pipe(
        library=_library_reply(want="list", about="regions of concentrated risk"),
        plan=_plan(task="list", named=[1]),
        answer_en="- Alpha [1]\n- Beta [1]",
        score=lambda q, x: 0.9 if "concentrated in" in x else 0.0,
    )
    q = "which regions does the climate report 2026 say risk is concentrated in"
    ans = p._metadata(q, q, "en", [STAFF], {})
    assert "Alpha" in ans.text and "no document" not in ans.text.lower()


def test_an_empty_library_result_stays_when_no_document_is_named(lib: _Library) -> None:
    lib.add("Other", "other.pdf", ["Nothing here."])
    p, _, _ = lib.pipe(library=_library_reply(want="list", about="piracy"), plan=_plan())
    ans = p._metadata("which documents are about piracy", "which documents are about piracy",
                      "en", [STAFF], {})  # fmt: skip
    assert "no document" in ans.text.lower()


def test_a_text_table_is_not_an_excel_file() -> None:
    from app.generation.document_plan import TYPES

    assert {"xlsx", "xls"} <= TYPES["excel"] and not {"csv", "tsv"} & TYPES["excel"]
    assert {"csv", "tsv"} <= TYPES["text"]


# ---------------------------------------------------------------- Phase 37b, 1: earlier versions
def _replace(lib: _Library, doc: str, text: str) -> None:
    """Give a document an earlier version with this text."""
    with lib.session() as s:
        d = s.get(Document, uuid.UUID(doc))
        assert d is not None
        s.add(
            DocumentVersion(
                document=d, version_no=0, file_name="old.pdf", file_type="pdf",
                sha256=uuid.uuid4().hex, size_bytes=1, storage_key="old", is_latest=False,
                unit_count=1, enrichment={}, status=VersionStatus.READY,
            )
        )  # fmt: skip
        s.commit()
    lib.passages.append({"doc": doc, "version": "old", "file": "old.pdf", "page": 1, "text": text,
                         "roles": (STAFF,), "old": True})  # fmt: skip


@pytest.mark.parametrize("which", ["earlier", "all"])
@pytest.mark.parametrize("named", [[1], []])
def test_an_unrelated_replaced_document_changes_nothing(
    lib: _Library, which: str, named: list[int]
) -> None:
    lib.add("Accident report 2019", "accident.pdf", ["The boat sank because of high wind."])
    other = lib.add("Canteen menu", "menu.pdf", ["Soup on Monday."])
    _replace(lib, other, "Fish on Monday.")
    p, llm, search = lib.pipe(plan=_plan(named=named), answer_en="High wind [1].")
    q = "why the boat sank in the accident of 2019"
    ans = p._versions(q, q, "en", [STAFF], {}, which, "fact")
    assert "High wind" in ans.text and len(llm.of("plan")) == 1
    assert not [kw for _, kw in search.asked if kw.get("versions", "latest") != "latest"]


def test_the_replaced_document_of_the_question_is_searched_in_its_old_version(
    lib: _Library,
) -> None:
    lib.add("Accident report 2019", "accident.pdf", ["The boat sank because of high wind."])
    menu = lib.add("Canteen menu", "menu.pdf", ["Soup on Monday."])
    _replace(lib, menu, "Fish on Monday.")
    p, llm, search = lib.pipe(plan=_plan(named=[2]), answer_en="Fish [1].")
    q = "what was on Monday in the earlier canteen menu"
    p._versions(q, q, "en", [STAFF], {}, "earlier", "fact")
    old = [kw for _, kw in search.asked if kw.get("versions") == "earlier"]
    assert old and all(kw["documents"] == [menu] for kw in old)
    assert "Fish on Monday" in llm.of("answer_en")[0]["sources"]


# ---------------------------------------------------------------- Phase 37b, 2: ask less
LAWS = ("Maternity leave is 90 days.", "Maternity leave is 120 days.")


def _laws(lib: _Library) -> None:
    lib.add("Labour Law 2003", "l2003.pdf", [LAWS[0]])
    lib.add("Labour Law 2025", "l2025.pdf", [LAWS[1]])


def test_the_newer_law_answers_and_the_older_one_is_named(lib: _Library) -> None:
    _laws(lib)
    p, llm, _ = lib.pipe(
        plan=_plan(named=[1, 2]), relation='{"relation": "newer"}', answer_en="120 days [1]."
    )
    ans = lib.ask(p, "maternity leave days in the labour law", "fact")
    given = llm.of("answer_en")[0]["sources"]
    assert LAWS[1] in given and LAWS[0] not in given
    assert "Labour Law 2025" in ans.text and "Labour Law 2003" in ans.text and not ans.not_found


@pytest.mark.parametrize(
    "titles", [("Labour Law", "Labour Law (copy)"), ("Labour Law 2003", "Labour Law")]
)
def test_without_two_dates_the_newer_one_is_not_guessed(
    lib: _Library, titles: tuple[str, str]
) -> None:
    for i, x in enumerate(titles):
        lib.add(x, f"{'ab'[i]}.pdf", [LAWS[i]])
    p, llm, _ = lib.pipe(plan=_plan(named=[1, 2]), relation='{"relation": "newer"}')
    ans = lib.ask(p, "maternity leave days in the labour law", "fact")
    assert ans.answer_state == "missing_input" and not llm.of("answer_en")


def test_a_law_of_next_year_is_not_in_force(lib: _Library) -> None:
    year = datetime.now(UTC).year
    for y, x in zip((2003, year, year + 1), (*LAWS, "Maternity leave is 150 days."), strict=True):
        lib.add(f"Labour Law {y}", f"l{y}.pdf", [x])
    p, llm, _ = lib.pipe(
        plan=_plan(named=[1, 2, 3]), relation='{"relation": "newer"}', answer_en="120 days [1]."
    )
    lib.ask(p, "maternity leave days in the labour law", "fact")
    assert LAWS[1] in llm.of("answer_en")[0]["sources"]
    assert "150" not in llm.of("answer_en")[0]["sources"]


def test_each_law_is_compared(lib: _Library) -> None:
    _laws(lib)
    p, llm, _ = lib.pipe(
        plan=_plan(named=[1, 2]),
        relation='{"relation": "each"}',
        answer_en="| 2003 | 2025 |\n|---|---|\n| 90 days [1] | 120 days [2] |",
        completeness='{"complete": true}',
    )
    ans = lib.ask(p, "maternity leave days according to each law", "fact")
    given = llm.of("answer_en")[0]["sources"]
    assert ans.route == "compare" and LAWS[0] in given and LAWS[1] in given


@pytest.mark.parametrize(("lang", "want"), [("en", "poverty.pdf"), ("ar", "faqr.pdf")])
def test_of_one_report_in_two_languages_the_question_decides(
    lib: _Library, lang: str, want: str
) -> None:
    lib.add("Poverty Report 2026", "poverty.pdf", ["Poverty affects 811 million people."])
    lib.add("تقرير الفقر 2026", "faqr.pdf", ["يعيش في الفقر 811 مليون شخص."])
    p, _, _ = lib.pipe(
        plan=_plan(named=[1, 2]),
        relation='{"relation": "translation"}',
        score=lambda q, x: 0.9,
        answer_en="811 million [1].",
        answer_ar="811 مليون شخص [1].",
    )
    q = "poverty report people" if lang == "en" else "كم عدد الفقراء في تقرير الفقر"
    ans = p._documents(q, q, lang, [STAFF], {}, "fact")
    assert {s.file_name for s in ans.sources} == {want}


def test_two_documents_of_one_language_are_no_translation(lib: _Library) -> None:
    _laws(lib)
    p, llm, _ = lib.pipe(plan=_plan(named=[1, 2]), relation='{"relation": "translation"}')
    ans = lib.ask(p, "maternity leave days in the labour law", "fact")
    assert ans.answer_state == "missing_input" and not llm.of("answer_en")


def test_a_comparison_of_unnamed_reports_uses_the_reports_that_search_finds(lib: _Library) -> None:
    lib.add("Boat report", "boat.pdf", ["Crew training was missing on the boat."])
    lib.add("Pipeline report", "pipe.pdf", ["Controller training was not sufficient."])
    lib.add("Menu", "menu.pdf", ["Soup."])
    sides = [{"about": x, "document": 0} for x in ("zzz one", "zzz two")]
    p, llm, _ = lib.pipe(
        plan=_plan(task="compare", sides=sides),
        answer_en="| Boat | Pipeline |\n|---|---|\n| missing [1] | not sufficient [2] |",
        completeness='{"complete": true}',
    )
    lib.ask(p, "what do both reports say about training", "compare")
    given = str(llm.of("answer_en")[0])
    assert "- Boat report:" in given and "- Pipeline report:" in given and "Menu" not in given


# ---------------------------------------------------------------- Phase 37b, 3: counts
WATER = [
    ["Name", "الاسم"], ["North Basin", "حوض الشمال"], ["South Watershed", "مستجمع الجنوب"],
    ["LEGEND", "مفتاح"], ["town", "مدينة"], ["West Basin", "حوض الغرب"], ["lake", "بحيرة"],
]  # fmt: skip


def _count_water(
    lib: _Library, monkeypatch: pytest.MonkeyPatch, tmp_path: Any, lang: str, sql: str, other: Any,
    first: str = "table", **plan: Any,
) -> tuple[Any, _Llm]:  # fmt: skip
    from app.generation import table_lane

    lib.add("Water plan", "water.pdf", ["Main basins."])
    [t], _ = detect_tables(WATER, 1)
    path = tmp_path / "w.duckdb"
    write_tables(path, [("u0_t1", t)])
    table = PermittedTable("w1", "u0_t1", str(uuid.uuid4()), "water.pdf", None, 1, "Name", 1.0)
    monkeypatch.setattr(table_lane, "permitted_tables", lambda *_, **__: [table])
    p, llm, _ = lib.pipe(
        score=lambda q, x: 0.9,
        plan=_plan(**plan),
        sql=json.dumps({"sql": sql, "table": "w1"}),
        rows=other,
        answer_en="There are 3 basins [1].",
        answer_ar="عدد الأحواض 3 [1].",
    )
    monkeypatch.setattr(p, "storage", SimpleNamespace(local_path=lambda _: path))
    q = "how many basins are in the table" if lang == "en" else "كم عدد الأحواض في الجدول"
    return p._documents(q, q, lang, [STAFF], {}, first), llm


ALL_ROWS = 'SELECT count(*) AS n FROM "w1" WHERE "is_total_row" IS NOT TRUE'


@pytest.mark.parametrize("lang", ["en", "ar"])
@pytest.mark.parametrize(
    ("first", "plan"),
    [("table", {"task": "calculate"}), ("list", {"task": "list", "counts": True}),
     ("fact", {"counts": True})],
)  # fmt: skip
def test_only_things_of_the_asked_kind_are_counted(
    lib: _Library, monkeypatch: pytest.MonkeyPatch, tmp_path: Any, lang: str, first: str, plan: Any
) -> None:
    ans, llm = _count_water(
        lib, monkeypatch, tmp_path, lang, ALL_ROWS, '{"other": [3, 4, 6, 99]}', first, **plan
    )
    evidence = llm.of(f"answer_{lang}")[0]["sources"]
    assert "n = 3" in evidence and "Rows used (3)" in evidence and "3 other rows" in evidence
    assert "South Watershed" in evidence and "LEGEND" not in evidence and "3" in ans.text


@pytest.mark.parametrize("reply", ['{"other": []}', "{}", '{"other": [1, 2, 3, 4, 5, 6]}'])
def test_a_count_of_entries_stays_the_count_of_all_rows(
    lib: _Library, monkeypatch: pytest.MonkeyPatch, tmp_path: Any, reply: str
) -> None:
    _, llm = _count_water(lib, monkeypatch, tmp_path, "en", ALL_ROWS, reply)
    assert "n = 6" in llm.of("answer_en")[0]["sources"]


@pytest.mark.parametrize(
    "sql",
    [
        ALL_ROWS + " AND \"Name\" LIKE '%Basin%'",
        'SELECT count(DISTINCT "Name") AS n FROM "w1" WHERE "is_total_row" IS NOT TRUE',
        'SELECT "Name", count(*) AS n FROM "w1" WHERE "is_total_row" IS NOT TRUE GROUP BY 1',
    ],
)
def test_a_query_that_already_chooses_rows_is_left_alone(
    lib: _Library, monkeypatch: pytest.MonkeyPatch, tmp_path: Any, sql: str
) -> None:
    _, llm = _count_water(lib, monkeypatch, tmp_path, "en", sql, '{"other": [1]}')
    assert not llm.of("rows")
