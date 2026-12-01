#!/usr/bin/env bash
# Build the two application images.
#   scripts/build_images.sh [--version 1.0.0] [--cpu]
# --cpu builds the backend with CPU-only torch (tests / machines without a GPU).
# Behind a proxy, export HTTPS_PROXY (and CA_BUNDLE=/path/ca.pem for TLS inspection).
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=1.0.0; FLAVOR=cu132; SUFFIX=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) VERSION="$2"; shift 2 ;;
    --cpu) FLAVOR=cpu; SUFFIX="-cpu"; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
ARGS=()
[[ -n "${HTTPS_PROXY:-}" ]] && ARGS+=(--network host --build-arg "HTTPS_PROXY=$HTTPS_PROXY" --build-arg "HTTP_PROXY=${HTTP_PROXY:-$HTTPS_PROXY}" --build-arg "NO_PROXY=${NO_PROXY:-}")
[[ -n "${CA_BUNDLE:-}" ]] && ARGS+=(--secret "id=ca,src=$CA_BUNDLE")
export DOCKER_BUILDKIT=1
docker build "${ARGS[@]}" -t "rag-frontend:$VERSION" frontend/
docker build "${ARGS[@]}" --build-arg "TORCH_FLAVOR=$FLAVOR" -t "rag-backend:$VERSION$SUFFIX" backend/
docker images --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | grep -E "^rag-(frontend|backend):$VERSION"
