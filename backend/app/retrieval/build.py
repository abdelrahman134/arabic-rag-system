"""Wire a Retriever from settings (CLI, evaluation, later the API)."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine, session_scope
from app.generation.prompts import load_prompt
from app.ingestion.enrich import EnrichmentClient
from app.ingestion.factory import _embedder
from app.retrieval.index import make_client
from app.retrieval.rerank import LocalReranker
from app.retrieval.search import Retriever, Translator

logger = logging.getLogger(__name__)
LANG_NAME = {"ar": "Arabic", "en": "English"}


def build_translator(settings: Settings, stats: Counter[str] | None = None) -> Translator:
    """Cached query translation through the ``LLM_*`` endpoint (None when unavailable)."""
    client = EnrichmentClient(settings, section="llm")
    prompt = load_prompt("query", "translate")
    counter = stats if stats is not None else Counter()

    def translate(query: str, target: str) -> str | None:
        with session_scope(settings) as s:
            r = client.complete(
                s, prompt, {"query": query, "target_language": LANG_NAME[target]}, counter
            )
        if r.text is None:
            return None
        line = next((x.strip() for x in r.text.splitlines() if x.strip()), "")
        return line or None

    translate.model_label = client.model_label  # type: ignore[attr-defined]
    return translate


def build_retriever(
    settings: Settings,
    *,
    collection: str | None = None,
    translate: bool = True,
    rerank: bool = True,
    stats: Counter[str] | None = None,
) -> Retriever:
    """Production wiring: local bge-m3 + reranker, Qdrant, optional query translation."""
    return Retriever(
        settings,
        make_client(settings),
        _embedder(settings),
        LocalReranker(settings) if rerank else None,
        sessionmaker(bind=get_engine(settings), expire_on_commit=False),
        build_translator(settings, stats) if translate else None,
        collection=collection,
    )


def role_ids_for(settings: Settings, names: Sequence[str]) -> list[int]:
    """Role ids for role names (unknown names are an error: never widen access)."""
    with session_scope(settings) as s:
        rows = {r.name: r.id for r in s.scalars(select(Role).where(Role.name.in_(names)))}
    missing = set(names) - set(rows)
    if missing:
        raise ValueError(f"unknown roles: {sorted(missing)}")
    return sorted(rows.values())
