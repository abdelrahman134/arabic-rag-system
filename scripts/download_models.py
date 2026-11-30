"""Download every model the system needs into ./models (development / offline bundle).

Models are mounted from local paths at runtime and never downloaded at startup
(CLAUDE.md §12). Hugging Face authentication, if needed, is supplied by the environment
(network secret / HF_TOKEN); this script never reads, prints or stores a token.

Usage: python scripts/download_models.py [--only docling,...]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"


def docling() -> None:
    """Docling layout (heron) + TableFormer models."""
    from docling.utils.model_downloader import download_models

    download_models(
        MODELS / "docling",
        with_layout=True,
        with_tableformer=True,
        with_code_formula=False,
        with_picture_classifier=False,
        with_rapidocr=False,
    )


def _hf(repo: str, target: Path) -> None:
    from huggingface_hub import snapshot_download

    snapshot_download(repo, local_dir=str(target))


def nuqta() -> None:
    """Nuqta-Arabic-OCR 0.8B (Apache-2.0) - OCR backend 'nuqta'."""
    _hf("SalahALHaismawi/Nuqta-Arabic-OCR-0.8B", MODELS / "ocr" / "nuqta-arabic-ocr-0.8b")


def vlm() -> None:
    """Qwen3-VL-4B-Instruct (Apache-2.0) - chart/diagram descriptions."""
    _hf("Qwen/Qwen3-VL-4B-Instruct", MODELS / "vlm" / "qwen3-vl-4b-instruct")


def embedding() -> None:
    """BAAI/bge-m3 (MIT) - dense embeddings (and tokenizer for chunk sizing)."""
    _hf("BAAI/bge-m3", MODELS / "embedding" / "bge-m3")


def reranker() -> None:
    """BAAI/bge-reranker-v2-m3 (Apache-2.0) - cross-encoder reranker."""
    _hf("BAAI/bge-reranker-v2-m3", MODELS / "reranker" / "bge-reranker-v2-m3")


REGISTRY = {
    "docling": docling,
    "nuqta": nuqta,
    "vlm": vlm,
    "embedding": embedding,
    "reranker": reranker,
}


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", default=",".join(REGISTRY))
    args = ap.parse_args(argv)
    for name in args.only.split(","):
        print(f"downloading {name} ...")
        REGISTRY[name]()
    print(f"models in {MODELS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
