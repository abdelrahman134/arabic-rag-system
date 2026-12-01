#!/usr/bin/env bash
# First-time server setup (run once, from the installation folder, as a user in the
# "docker" group). Idempotent: an existing .env or TLS certificate is never overwritten.
#
#   scripts/setup_server.sh --profile 12gb --server-name rag.example.local
#
# It checks the prerequisites, creates the data folders, writes .env with random secrets
# (configs/production.env + the hardware profile) and a self-signed TLS certificate if
# none is present. It does not start anything: see docs/INSTALL.md.
set -euo pipefail
cd "$(dirname "$0")/.."

PROFILE=12gb
SERVER_NAME=_
GPU_CHECK=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile) PROFILE="$2"; shift 2 ;;
    --server-name) SERVER_NAME="$2"; shift 2 ;;
    --skip-gpu-check) GPU_CHECK=0; shift ;;  # staging / CPU-only test machines
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
PROFILE_FILE="configs/profile_${PROFILE}.env"
[[ "$PROFILE" == 24gb ]] && PROFILE_FILE=configs/profile_24gb_plus.env
[[ -f "$PROFILE_FILE" ]] || { echo "no profile $PROFILE_FILE" >&2; exit 2; }

ok()   { printf '  [ok]   %s\n' "$*"; }
warn() { printf '  [warn] %s\n' "$*"; }
fail() { printf '  [FAIL] %s\n' "$*"; FAILED=1; }
FAILED=0

echo "1. Prerequisites"
command -v docker >/dev/null && ok "docker $(docker --version | awk '{print $3}' | tr -d ,)" || fail "docker is not installed"
docker compose version >/dev/null 2>&1 && ok "docker compose v2" || fail "docker compose v2 plugin missing"
if [[ $GPU_CHECK == 0 ]]; then
  warn "GPU check skipped (--skip-gpu-check): CPU-only test machine"
elif command -v nvidia-smi >/dev/null; then
  ok "GPU: $(nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader | head -1)"
else
  fail "nvidia-smi not found (NVIDIA driver)"
fi
docker info 2>/dev/null | grep -qi nvidia && ok "NVIDIA container runtime" || warn "NVIDIA container toolkit not detected (docker info)"
command -v openssl >/dev/null && ok "openssl" || fail "openssl missing (secrets, TLS)"
FREE_GB=$(df -Pk . | awk 'NR==2 {print int($4/1024/1024)}')
(( FREE_GB >= 150 )) && ok "${FREE_GB} GB free" || warn "only ${FREE_GB} GB free (150+ recommended: images, models, documents, backups)"
[[ $FAILED == 0 ]] || { echo "fix the failures above, then run again" >&2; exit 1; }

echo "2. Folders"
mkdir -p data/storage data/tls data/qdrant-snapshots data/backups models
# the backend runs as uid 10001 inside its container
if [[ "$(stat -c %u data/storage)" != 10001 ]]; then
  if chown 10001:10001 data/storage 2>/dev/null || sudo chown 10001:10001 data/storage; then ok "data/storage owned by uid 10001"; fi
else ok "data/ ready"; fi

echo "3. Settings (.env)"
if [[ -f .env ]]; then
  ok ".env exists: left unchanged"
else
  rnd() { openssl rand -base64 48 | tr -d '/+=\n' | cut -c1-"$1"; }
  {
    cat configs/production.env
    echo
    echo "# --- hardware profile: $PROFILE_FILE"
    grep -vE '^\s*(#|$)' "$PROFILE_FILE" | grep -vE '^(ALLOW_REMOTE_MODELS|LLM_PROVIDER)='
  } > .env
  sed -i "s|^POSTGRES_PASSWORD=__GENERATE__|POSTGRES_PASSWORD=$(rnd 32)|; s|^AUTH_JWT_SECRET=__GENERATE__|AUTH_JWT_SECRET=$(rnd 64)|; s|^QDRANT_API_KEY=__GENERATE__|QDRANT_API_KEY=$(rnd 40)|; s|^SERVER_NAME=_ |SERVER_NAME=${SERVER_NAME} |" .env
  chmod 600 .env
  ok ".env written (secrets generated, mode 600). Set LLM_DIR / LLM_MODEL after choosing the model."
fi

echo "4. TLS certificate"
if [[ -f data/tls/cert.pem && -f data/tls/key.pem ]]; then
  ok "data/tls/cert.pem present"
else
  CN="${SERVER_NAME/#_/localhost}"
  openssl req -x509 -nodes -newkey rsa:3072 -days 825 -subj "/CN=${CN}" \
    -addext "subjectAltName=DNS:${CN},DNS:localhost,IP:127.0.0.1" \
    -keyout data/tls/key.pem -out data/tls/cert.pem 2>/dev/null
  chmod 600 data/tls/key.pem
  warn "self-signed certificate created for ${CN}: replace data/tls/{cert,key}.pem with one from your organisation's CA"
fi

echo
echo "Next: load images and models (scripts/install_offline.sh, or 'make models' with internet),"
echo "      choose the LLM (docs/GPU_REMEASURE.md #19), apply the firewall rules (docs/INSTALL.md),"
echo "      then: docker compose -f docker-compose.prod.yml up -d && make doctor"
