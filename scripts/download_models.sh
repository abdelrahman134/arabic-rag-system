#!/usr/bin/env bash
# Download model weights into ./models (needs internet). Same options as
# scripts/download_models.py, for example:
#   scripts/download_models.sh                                   # embedding, reranker, OCR, VLM, Docling
#   scripts/download_models.sh --only none --llm Qwen/Qwen3-8B-AWQ
#   scripts/download_models.sh --only none --gguf bartowski/google_gemma-4-26B-A4B-it-GGUF:google_gemma-4-26B-A4B-it-Q4_K_M.gguf
#   scripts/download_models.sh --only none --benchmark            # every model in configs/benchmark_models.yaml
set -euo pipefail
cd "$(dirname "$0")/.."
PY=backend/.venv/bin/python
[[ -x $PY ]] || { echo "run 'make install' first (creates backend/.venv)" >&2; exit 1; }
exec "$PY" scripts/download_models.py "$@"
