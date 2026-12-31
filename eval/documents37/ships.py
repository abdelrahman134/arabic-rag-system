"""A few thousand invented ship texts in the test collection, next to the documents.

In the real library the ship texts outnumber the documents; the test must have them too, or
finding 1 (ship texts take the places of documents) cannot show. They go into the collection
only, readable by every role.

    python -m eval.documents37.ships [how many]
"""

from __future__ import annotations

import json
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.settings import get_settings
from app.db.models import Role
from app.db.session import session_scope
from app.retrieval.embeddings import build_embedder
from app.retrieval.index import QdrantIndex, make_client
from app.retrieval.sparse import document_vector
from eval.ssb.synthetic.generate import write

BATCH = 128


def texts(n: int) -> list[tuple[str, str]]:
    """(id, text) of ``n`` invented records from several seeds of the ship data generator."""
    out: list[tuple[str, str]] = []
    seed = 3700
    while len(out) < n:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), seed)
            for line in (Path(tmp) / "documents.jsonl").open(encoding="utf-8"):
                r = json.loads(line)
                out.append((f"{seed}:{r['id']}", r["text"]))
        seed += 1
    return out[:n]


def main(n: int) -> None:
    s = get_settings()
    if not s.qdrant.collection_alias.startswith("chunks37"):
        raise SystemExit("only for the test collection (QDRANT_COLLECTION_ALIAS=chunks37)")
    embedder = build_embedder(s)
    index = QdrantIndex(
        make_client(s), s.qdrant.collection_alias, s.qdrant.collection, embedder.dim
    )
    with session_scope() as db:
        roles = sorted(db.scalars(select(Role.id)))
    records = texts(n)
    now = datetime.now(UTC).isoformat()
    for i in range(0, len(records), BATCH):
        part = records[i : i + BATCH]
        points: list[dict[str, Any]] = []
        for (rid, text), vec in zip(part, embedder.embed([t for _, t in part]), strict=True):
            idx, vals = document_vector(text, s.qdrant.bm25_avg_len)
            pid = uuid.uuid5(uuid.NAMESPACE_URL, f"p37-ship:{rid}")
            name = rid.split(":", 1)[1].replace(":", "_") + ".json"
            points.append({
                "id": pid, "dense": vec, "sparse_indices": idx, "sparse_values": vals,
                "payload": {
                    "chunk_id": str(pid), "document_id": str(pid), "version_id": str(pid),
                    "is_latest": True, "corpus": "ssb", "review_ok": True, "file_name": name,
                    "allowed_role_ids": roles, "text": text, "context_header": "",
                    "language": "en", "indexed_at": now,
                },
            })  # fmt: skip
        index.upsert(points)
        print(min(i + BATCH, len(records)), "of", len(records), flush=True)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2500)
