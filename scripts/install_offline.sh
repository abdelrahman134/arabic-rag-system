#!/usr/bin/env bash
# Install from the offline bundle on the air-gapped server. Run from INSIDE the bundle
# folder (bundle/rag-<version>/), with Docker, the NVIDIA driver and the NVIDIA
# container toolkit already installed (docs/INSTALL.md, "Prerequisites").
#
#   scripts/install_offline.sh --target /opt/rag --profile 12gb --server-name rag.example.local
#
# Steps: verify checksums -> docker load every image -> copy deploy files and models to
# the target -> verify models against MANIFEST.json -> scripts/setup_server.sh (folders,
# .env with random secrets, TLS). Needs no network. It does not start the stack: set
# LLM_DIR / LLM_MODEL in .env, then `docker compose -f docker-compose.prod.yml up -d`.
# For an upgrade, the same command keeps .env, data/ and the TLS certificate.
set -euo pipefail
BUNDLE="$(cd "$(dirname "$0")/.." && pwd)"
TARGET=/opt/rag; PROFILE=12gb; SERVER_NAME=_; VERIFY=1; SETUP_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --profile) PROFILE="$2"; shift 2 ;;
    --server-name) SERVER_NAME="$2"; shift 2 ;;
    --skip-verify) VERIFY=0; shift ;;
    --skip-gpu-check) SETUP_ARGS+=(--skip-gpu-check); shift ;;  # staging / CPU-only test
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
VERSION=$(cat "$BUNDLE/VERSION")
echo "installing rag $VERSION from $BUNDLE into $TARGET"

if [[ $VERIFY == 1 ]]; then
  echo "1/5 verifying the bundle (SHA256SUMS)"
  ( cd "$BUNDLE" && sha256sum --quiet -c SHA256SUMS ) || { echo "bundle damaged: checksum mismatch" >&2; exit 1; }
fi

echo "2/5 loading images"
for f in "$BUNDLE"/images/*.tar; do docker load -i "$f" | tail -1; done

echo "3/5 copying deploy files and models"
mkdir -p "$TARGET"
for item in docker-compose.prod.yml Makefile README.md VERSION configs scripts docs loadtest eval wheels; do
  [[ -e "$BUNDLE/$item" ]] && cp -a "$BUNDLE/$item" "$TARGET/"
done
mkdir -p "$TARGET/models"
cp -a "$BUNDLE/models/." "$TARGET/models/"

echo "4/5 verifying models against MANIFEST.json"
python3 - "$TARGET/models" <<'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
files = json.loads((root / "MANIFEST.json").read_text())["files"]
bad = [p for p, m in files.items() if not (root / p).is_file() or (root / p).stat().st_size != m["size"]]
print(f"  {len(files) - len(bad)} of {len(files)} model files OK")
sys.exit(1 if bad else 0)
PY

echo "5/5 server setup"
cd "$TARGET"
grep -q "^RAG_VERSION=" .env 2>/dev/null && sed -i "s/^RAG_VERSION=.*/RAG_VERSION=$VERSION/" .env
scripts/setup_server.sh --profile "$PROFILE" --server-name "$SERVER_NAME" "${SETUP_ARGS[@]}"
grep -q "^RAG_VERSION=$VERSION" .env || sed -i "s/^RAG_VERSION=.*/RAG_VERSION=$VERSION/" .env
echo
echo "installed. Next (docs/INSTALL.md): set LLM_DIR / LLM_MODEL in $TARGET/.env, apply the firewall,"
echo "  cd $TARGET && docker compose -f docker-compose.prod.yml up -d && make doctor"
echo "  python3 -m app.cli create-user ... (inside the api container) for the first administrator"
