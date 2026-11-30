"""Build the "with chunk descriptions" index variant for the Phase 3 comparison.

For every processed version of the ingested corpus, runs the production ``enrich`` stage
(chunk context descriptions + document/section summaries through the ``ENRICH_*`` LLM,
cached, quota-safe) and the production ``embed`` stage into a **separate** Qdrant
collection, keeping each version's is_latest flag. The original collection (built when
the enrichment LLM was unavailable, i.e. without descriptions) is left untouched, so both
variants can be evaluated on identical chunks.

Run (from backend/):
  python -m eval.description_variant --collection chunks_bge-m3_v1_desc --alias chunks_desc
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.models import DocumentVersion, VersionStatus
from app.db.session import get_engine
from app.ingestion.factory import _embedder, _enricher
from app.ingestion.pipeline import StageContext
from app.ingestion.stages.indexing import EmbedStage, EnrichStage
from app.retrieval.index import QdrantIndex, make_client
from app.services.storage import LocalStorage


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--collection", required=True, help="physical name of the new collection")
    ap.add_argument("--alias", required=True, help="alias the evaluation queries")
    args = ap.parse_args(argv)
    settings = Settings()
    embedder = _embedder(settings)
    index = QdrantIndex(make_client(settings), args.alias, args.collection, embedder.dim)
    index.ensure()
    enrich, embed = EnrichStage(_enricher(settings)), EmbedStage(embedder, index)
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    totals: Counter[str] = Counter()
    with factory() as s:
        ids = [
            v.id
            for v in s.scalars(
                select(DocumentVersion)
                .where(
                    DocumentVersion.status.in_([VersionStatus.READY, VersionStatus.NEEDS_REVIEW])
                )
                .order_by(DocumentVersion.file_name)
            )
        ]
    for i, vid in enumerate(ids, 1):
        with factory() as s:
            v = s.get(DocumentVersion, vid)
            assert v is not None
            done = (v.enrichment or {}).get("chunk_descriptions", {})
            if done and set(done) <= {"ok", "cached"} and index.count_version(v.id) > 0:
                print(f"[{i}/{len(ids)}] {v.file_name}: already done", flush=True)
                continue  # resume: finished in an earlier (stopped) run
            status = v.status
            v.status = VersionStatus.CHUNKING  # the state these stages expect (restored below)
            ctx = StageContext(s, settings, LocalStorage(settings.storage_root), v)
            enrich.reset(ctx)
            enrich.run(ctx)
            embed.reset(ctx)
            embed.run(ctx)
            v.status = status  # stages move status; the variant must not change the version
            s.commit()
            index.set_latest(v.id, bool(v.is_latest))
            totals.update(ctx.stats)
            done = dict(v.enrichment.get("chunk_descriptions", {}))
            print(f"[{i}/{len(ids)}] {v.file_name}: {done}", flush=True)
    print({k: n for k, n in totals.items() if k.startswith("llm_") or k == "points"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
