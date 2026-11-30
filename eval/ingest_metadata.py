"""Write the ingestion metadata file (document key, title, roles, version order) for the
synthetic corpus, so ``python -m app.cli ingest`` registers versions and visibility exactly
as the manifest defines them.

Run: ``python -m eval.ingest_metadata --corpus eval/corpus --out eval/corpus/ingest.json``
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from eval.generate_corpus.manifest import Manifest


def build(corpus: Path, only: list[str] | None = None) -> dict[str, object]:
    """Metadata dict for every manifest file (optionally a subset of paths)."""
    m = Manifest.load(corpus / "manifest.json")
    files = [
        {
            "path": f.path,
            "document_key": f.document_key,
            "title": f.title,
            "roles": f.allowed_roles,
            "order": f.version,
        }
        for f in m.files
        if only is None or f.path in only
    ]
    return {"files": files}


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", type=Path, default=Path("eval/corpus"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", help="comma-separated subset of corpus paths")
    args = ap.parse_args(argv)
    data = build(args.corpus, args.only.split(",") if args.only else None)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    print(f"wrote {len(data['files'])} entries to {args.out}")  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(main())
