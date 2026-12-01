#!/usr/bin/env bash
# Build the offline bundle for an air-gapped server (run on a machine WITH internet).
#
#   scripts/build_offline_bundle.sh --llm Qwen/Qwen3-8B-AWQ [--version 1.0.0] [--out bundle] [--cuda12]
#   --cuda12: backend with CUDA 12.6 for drivers 570-579 (image tag <version>-cu12;
#             set RAG_BACKEND_IMAGE=rag-backend:<version>-cu12 in .env, docs/INSTALL.md 1.1)
#
# Contents of bundle/rag-<version>/:
#   images/*.tar     every Docker image (docker save): backend (CUDA), frontend, postgres,
#                    valkey, qdrant, vllm
#   models/          all model weights incl. every benchmark candidate + MANIFEST.json
#   wheels/          Python wheels for the load test (locust), installable without internet
#   deploy files     docker-compose.prod.yml, configs/, scripts/, docs/, loadtest/,
#                    Makefile, eval/ (evaluation code, dataset, synthetic corpus)
#   SHA256SUMS       checksums of everything, verified by scripts/install_offline.sh
# Copy the folder to the server (disk / approved transfer), then run
# scripts/install_offline.sh from inside it.
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=1.0.0; LLM=""; OUTROOT=bundle; SKIP_MODELS=0; CUDA_ARGS=(); BACKEND_TAG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) VERSION="$2"; shift 2 ;;
    --llm) LLM="$2"; shift 2 ;;
    --out) OUTROOT="$2"; shift 2 ;;
    --skip-model-download) SKIP_MODELS=1; shift ;;
    --cuda12) CUDA_ARGS=(--cuda12); BACKEND_TAG="-cu12"; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
[[ -n "$LLM" ]] || echo "warning: no --llm given; the bundle has no generation model (add it later)" >&2
OUT="$(realpath -m "$OUTROOT/rag-$VERSION")"
mkdir -p "$OUT/images" "$OUT/wheels"

echo "1/5 application images"
scripts/build_images.sh --version "$VERSION" "${CUDA_ARGS[@]}"

echo "2/5 third-party images"
mapfile -t THIRD < <(grep -vE '^\s*(#|$)' configs/images.txt)
for img in "${THIRD[@]}"; do
  for i in 1 2 3 4; do docker pull "$img" && break; sleep $((i * 15)); done
done

echo "3/5 docker save"
for img in "rag-backend:$VERSION$BACKEND_TAG" "rag-frontend:$VERSION" "${THIRD[@]}"; do
  f="$OUT/images/$(echo "$img" | tr '/:' '__').tar"
  docker save -o "$f" "$img"
  echo "  $img -> $(du -h "$f" | cut -f1)"
done

echo "4/5 models"
if [[ $SKIP_MODELS == 0 ]]; then
  backend/.venv/bin/python scripts/download_models.py ${LLM:+--llm "$LLM"} --benchmark
else
  backend/.venv/bin/python scripts/download_models.py --manifest-only
fi
mkdir -p "$OUT/models"
cp -a models/. "$OUT/models/"

echo "5/5 deploy files and load-test wheels"
cp -a docker-compose.prod.yml Makefile README.md configs scripts docs loadtest "$OUT/"
# evaluation code, dataset and synthetic corpus (make benchmark-models, the load test)
mkdir -p "$OUT/eval"
( cd eval && find . -type f ! -path './reports/*' ! -path './real_world/files/*' ! -path '*/__pycache__/*' -print0 \
    | xargs -0 -I{} cp --parents {} "$OUT/eval/" )
mkdir -p "$OUT/eval/reports"
python3 -m pip download -q -d "$OUT/wheels" -r loadtest/requirements.txt \
  --only-binary=:all: --python-version 3.12 --platform manylinux2014_x86_64 \
  --platform manylinux_2_28_x86_64 --platform any
rm -rf "$OUT/loadtest/.venv" "$OUT/loadtest/results" "$OUT/scripts/__pycache__"
echo "$VERSION" > "$OUT/VERSION"
( cd "$OUT" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS )
du -sh "$OUT"
echo "bundle ready: $OUT"
