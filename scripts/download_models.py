"""Download every model the system needs into ./models (development / offline bundle).

Models are mounted from local paths at runtime and never downloaded at startup
(CLAUDE.md §12). Hugging Face authentication, if needed, is supplied by the environment
(network secret / HF_TOKEN); this script never reads, prints or stores a token.

Usage:
    python scripts/download_models.py                       # every model below
    python scripts/download_models.py --only embedding,reranker
    python scripts/download_models.py --llm Qwen/Qwen3-8B-AWQ   # + the generation LLM
    python scripts/download_models.py --gguf \
        bartowski/google_gemma-4-26B-A4B-it-GGUF:google_gemma-4-26B-A4B-it-Q4_K_M.gguf
                                                             # + a GGUF file for llama.cpp
    python scripts/download_models.py --manifest-only        # just (re)write MANIFEST.json

The LLM is chosen on the GPU server (docs/GPU_REMEASURE.md #19), so it is a parameter:
it goes to models/llm/<repo name>, which vLLM mounts read-only. ``MANIFEST.json`` records
the size and SHA-256 of every file; ``make doctor`` and the offline install verify it.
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


def llm(repo: str) -> None:
    """The generation LLM (licence checked per candidate: GPU_REMEASURE #19)."""
    _hf(repo, MODELS / "llm" / repo.split("/")[-1])


def gguf(spec: str) -> None:
    """One GGUF file for llama.cpp (``repo:file``) into models/gguf/<file>."""
    from huggingface_hub import hf_hub_download

    repo, _, filename = spec.partition(":")
    if not filename.endswith(".gguf"):
        raise SystemExit(f"--gguf expects repo:file.gguf, got {spec!r}")
    hf_hub_download(repo, filename, local_dir=str(MODELS / "gguf"))


def write_manifest() -> int:
    """Size + SHA-256 of every model file (verification after copying to the server)."""
    import hashlib
    import json

    files = {}
    for f in sorted(MODELS.rglob("*")):
        if not f.is_file() or f.name == "MANIFEST.json" or ".cache" in f.parts:
            continue
        h = hashlib.sha256()
        with f.open("rb") as fh:
            while block := fh.read(1 << 20):
                h.update(block)
        files[str(f.relative_to(MODELS))] = {"size": f.stat().st_size, "sha256": h.hexdigest()}
    (MODELS / "MANIFEST.json").write_text(
        json.dumps({"files": files}, indent=1, sort_keys=True), "utf-8"
    )
    return len(files)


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
    ap.add_argument(
        "--llm", action="append", default=[], help="Hugging Face repo of an LLM (repeatable)"
    )
    ap.add_argument("--gguf", action="append", default=[], help="repo:file.gguf (repeatable)")
    ap.add_argument(
        "--benchmark",
        action="store_true",
        help="also every candidate of configs/benchmark_models.json (make benchmark-models)",
    )
    ap.add_argument("--manifest-only", action="store_true", help="only write MANIFEST.json")
    args = ap.parse_args(argv)
    if not args.manifest_only:
        for name in [n for n in args.only.split(",") if n and n != "none"]:
            print(f"downloading {name} ...")
            REGISTRY[name]()
        for repo in args.llm:
            print(f"downloading LLM {repo} ...")
            llm(repo)
        if args.benchmark:
            import json

            cfg = json.loads((ROOT / "configs" / "benchmark_models.json").read_text("utf-8"))
            for cand in cfg["candidates"]:
                print(f"downloading benchmark candidate {cand['name']} ...")
                try:
                    llm(cand["repo"]) if cand["runtime"] == "vllm" else gguf(cand["gguf"])
                except Exception as exc:  # gated repos need access approval first
                    print(f"  skipped {cand['name']}: {type(exc).__name__}: {exc}")
        for spec in args.gguf:
            print(f"downloading GGUF {spec} ...")
            gguf(spec)
    print(f"MANIFEST.json: {write_manifest()} files")
    print(f"models in {MODELS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
