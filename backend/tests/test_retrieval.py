"""Retrieval: permission and is_latest filters run inside Qdrant (non-negotiable #1)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from app.core.settings import Settings
from app.retrieval.index import QdrantIndex
from app.retrieval.search import Retriever, permission_filter
from app.retrieval.sparse import document_vector

DIM = 8


class _Embedder:
    name, dim = "fake", DIM

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * (DIM - 1) for _ in texts]  # everything equally similar

    def count_tokens(self, text: str) -> int:
        return len(text.split())


class _Reranker:
    name = "fake"

    def __init__(self, scores: dict[str, float]) -> None:
        self.scores = scores

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        return [self.scores.get(p.split()[0], 0.5) for p in passages]


def _no_users() -> Any:
    """Empty database: no role holds the SSB-wide permission, so roles stay as given."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.db.models import Base

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return Session(engine)


@pytest.fixture
def qdrant_index() -> Any:
    from qdrant_client import QdrantClient

    s = Settings()
    try:
        client = QdrantClient(url=s.qdrant.url, timeout=5)
        client.get_collections()
    except Exception:
        pytest.skip("Qdrant not reachable (run `make up`)")
    name = f"test_perm_{uuid.uuid4().hex[:8]}"
    index = QdrantIndex(client, name + "_alias", name, DIM)
    index.ensure()
    yield client, index
    client.delete_collection(name)


def _point(text: str, roles: list[int], latest: bool) -> dict[str, Any]:
    idx, vals = document_vector(text, 10)
    pid = uuid.uuid4()
    return {
        "id": pid,
        "dense": [1.0] + [0.0] * (DIM - 1),
        "sparse_indices": idx,
        "sparse_values": vals,
        "payload": {
            "chunk_id": str(pid),
            "document_id": "d",
            "version_id": str(pid),
            "is_latest": latest,
            "file_name": text.split()[0] + ".pdf",
            "allowed_role_ids": roles,
            "text": text,
            "context_header": "",
        },
    }


def test_permission_and_latest_filters_inside_qdrant(qdrant_index: Any) -> None:
    client, index = qdrant_index
    index.upsert(
        [
            _point("public سياسة الإجازة 30 يوماً", [1, 2, 3], True),
            _point("salary سلم الرواتب للمرتبة B", [2, 3], True),  # hr, executive
            _point("restructuring دمج الإدارات 2027", [3], True),  # executive only
            _point("old_policy سياسة الإجازة 21 يوماً", [1, 2, 3], False),  # superseded version
        ]
    )
    s = Settings()
    r = Retriever(s, client, _Embedder(), None, _no_users, collection=index.alias)  # type: ignore[arg-type,return-value]
    seen = {
        roles: {
            h.file_name
            for h in r.search(
                "سياسة الإجازة الرواتب دمج", list(roles), expand=False, top_k=10
            ).candidates
        }
        for roles in [(1,), (2,), (3,), (1, 2)]
    }
    assert seen[(1,)] == {"public.pdf"}
    assert seen[(2,)] == {"public.pdf", "salary.pdf"}
    assert seen[(3,)] == {"public.pdf", "salary.pdf", "restructuring.pdf"}
    assert seen[(1, 2)] == {"public.pdf", "salary.pdf"}
    assert all("old_policy.pdf" not in v for v in seen.values())
    # no roles: nothing (never "no filter")
    assert r.search("سياسة", [], expand=False).candidates == []


def test_threshold_gives_not_found(qdrant_index: Any) -> None:
    client, index = qdrant_index
    index.upsert([_point("public سياسة الإجازة", [1], True)])
    r = Retriever(
        Settings(),
        client,
        _Embedder(),
        _Reranker({"public": 0.02}),
        _no_users,
        collection=index.alias,
    )  # type: ignore[arg-type,return-value]
    res = r.search("ما راتب المدير العام؟", [1], min_score=0.1, expand=False)
    assert res.not_found and res.hits == [] and res.candidates


def test_filter_shape() -> None:
    f = permission_filter([2, 5])
    must = str(f.must)
    assert "is_latest" in must and "allowed_role_ids" in must and "review_ok" in must
    # An operator can opt needs_review documents back into retrieval.
    assert "review_ok" not in str(permission_filter([2, 5], include_needs_review=True))


def test_threshold_gates_query_not_each_hit(qdrant_index: Any) -> None:
    """Once the best hit passes min_score, a weaker second source is kept (compare)."""
    client, index = qdrant_index
    index.upsert(
        [
            _point("contract قيمة العقد", [1], True),
            _point("procedure حد الشراء المباشر", [1], True),
            _point("noise نص غير ذي صلة", [1], True),
        ]
    )
    r = Retriever(
        Settings(),
        client,
        _Embedder(),
        _Reranker({"contract": 0.7, "procedure": 0.05, "noise": 0.001}),
        _no_users,
        collection=index.alias,
    )  # type: ignore[arg-type,return-value]
    res = r.search("قارن", [1], min_score=0.22, expand=False)
    assert [h.file_name for h in res.hits] == ["contract.pdf", "procedure.pdf"]


def test_cross_lingual_rescue_uses_translation(qdrant_index: Any) -> None:
    """Below the threshold, candidates are re-scored against the translated query."""
    client, index = qdrant_index
    index.upsert([_point("policy MFA is mandatory for remote access", [1], True)])

    class _ByQuery(_Reranker):
        def score(self, query: str, passages: Sequence[str]) -> list[float]:
            return [0.9 if query.startswith("When") else 0.03 for _ in passages]

    r = Retriever(Settings(), client, _Embedder(), _ByQuery({}), _no_users, collection=index.alias)  # type: ignore[arg-type,return-value]
    r.translator = lambda q, lang: "When is MFA mandatory?"  # type: ignore[assignment]
    res = r.search("متى تكون المصادقة متعددة العوامل إلزامية؟", [1], min_score=0.22, expand=False)
    assert [h.file_name for h in res.hits] == ["policy.pdf"]
    assert "rescored against the translated query" in res.notes


class _BySide(_Reranker):
    """0.9 when question and passage are in the same language, else 0.03."""

    def __init__(self) -> None:
        super().__init__({})
        self.calls: list[tuple[str, int]] = []

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        self.calls.append((query, len(passages)))
        ar = "متى" in query
        return [0.9 if ("سياسة" in p) == ar else 0.03 for p in passages]


@pytest.mark.parametrize(("how", "found"), [("own", 2), ("max", 2), ("original", 1)])
def test_passages_are_scored_in_their_own_language(
    qdrant_index: Any, monkeypatch: pytest.MonkeyPatch, how: str, found: int
) -> None:
    client, index = qdrant_index
    points = [_point("policy MFA is mandatory", [1], True), _point("سياسة المصادقة", [1], True)]
    points[0]["payload"]["language"], points[1]["payload"]["language"] = "en", "ar"
    index.upsert(points)
    monkeypatch.setenv("RETRIEVAL_RERANK_QUERY", how)
    monkeypatch.setenv("RETRIEVAL_DENSE_TRANSLATED", "true")
    rr = _BySide()
    r = Retriever(Settings(), client, _Embedder(), rr, _no_users, collection=index.alias)  # type: ignore[arg-type,return-value]
    r.translator = lambda q, lang: "When is MFA mandatory?"  # type: ignore[assignment]
    res = r.search("متى تكون المصادقة إلزامية؟", [1], min_score=0.22, expand=False)
    assert len([h for h in res.hits if (h.rerank_score or 0) > 0.5]) == found
    assert sum(n for _, n in rr.calls) == {"own": 2, "max": 4, "original": 2}[how]


def test_copy_keeps_vectors_payload_and_role_filter(qdrant_index: Any) -> None:
    client, index = qdrant_index
    index.upsert([_point("policy one", [1], True), _point("policy two", [2], True)])
    name = index.collection + "_copy"
    copy = QdrantIndex(client, name + "_alias", name, DIM)
    copy.ensure()
    try:
        assert copy.copy_from(index.collection) == copy.count() == 2
        r = Retriever(Settings(), client, _Embedder(), None, _no_users, collection=name)  # type: ignore[arg-type,return-value]
        assert len(r.search("policy", [1], expand=False, rerank=False).hits) == 1
    finally:
        client.delete_collection(name)


def test_only_scanned_latest_versions_are_read_again() -> None:
    from app.cli import scanned_versions
    from app.db.models import Document, DocumentVersion, ExtractionPath, Unit, UnitType

    s = _no_users()
    for name, path, latest in (
        ("scan.pdf", ExtractionPath.OCR, True),
        ("old_scan.pdf", ExtractionPath.OCR, False),
        ("text.pdf", ExtractionPath.DIRECT, True),
    ):
        d = Document(title=name, document_key=name)
        v = DocumentVersion(
            document=d,
            version_no=1,
            file_name=name,
            sha256=name,
            storage_key=name,
            file_type="pdf",
            size_bytes=1,
            is_latest=latest,
        )
        s.add(Unit(version=v, ordinal=1, unit_type=UnitType.PAGE, extraction_path=path))
    s.commit()
    assert [n for _, n in scanned_versions(s)] == ["scan.pdf"]
