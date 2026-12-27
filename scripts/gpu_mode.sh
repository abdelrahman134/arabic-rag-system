#!/usr/bin/env bash
# One command to switch the 12 GB GPU between its two jobs. Never both at once.
#
#   scripts/gpu_mode.sh ingest   chat pauses with a message, the LLM leaves the GPU, waiting scans
#                                are read on the GPU, the LLM comes back, chat opens
#   scripts/gpu_mode.sh chat     back to chat now (also after a crash or a power cut)
#   scripts/gpu_mode.sh status   what is running
#
# Any error, Ctrl+C included, ends in chat mode. Pages already read are kept, so the next
# "ingest" continues. INGEST_CMD, INGEST_VOLUMES and JOB_IMAGE replace the job, its folders and
# its image (used by the OCR measurement); the running application keeps its own image.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -n "${COMPOSE_FILE:-}" ]]; then DC=(docker compose); else DC=(docker compose -f docker-compose.prod.yml); fi
env_value() { sed -n "s/^$1=//p" .env 2>/dev/null | tail -1 | sed 's/[[:space:]]*#.*//; s/^"//; s/"$//'; }
LLM="${LLM_SERVICE:-$(env_value COMPOSE_PROFILES)}"; LLM="${LLM:-vllm}"
WAIT="${LLM_START_TIMEOUT:-900}"
say() { echo "[$(date +%H:%M:%S)] $*"; }
app() { RAG_BACKEND_IMAGE="${JOB_IMAGE:-${RAG_BACKEND_IMAGE:-$(env_value RAG_BACKEND_IMAGE)}}" "${DC[@]}" run --rm --no-deps -T "$@"; }
# the note is written through the api container: the storage folder belongs to its user
note() { "${DC[@]}" exec -T api python -m app.cli maintenance "$@" 2>/dev/null || app -e NVIDIA_VISIBLE_DEVICES=void worker python -m app.cli maintenance "$@"; }

health() {
  local id; id=$("${DC[@]}" ps -q "$LLM" 2>/dev/null | head -1)
  [[ -n "$id" ]] || { echo absent; return; }
  docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id"
}

to_chat() {
  say "chat mode: starting the language model ($LLM)"
  "${DC[@]}" up -d --no-deps "$LLM" worker
  local end=$((SECONDS + WAIT))
  until [[ "$(health)" == healthy ]]; do
    if ((SECONDS > end)); then
      say "STOPPED: $LLM is not healthy after ${WAIT}s. Chat stays paused. Look at: docker compose -f docker-compose.prod.yml logs --tail 50 $LLM"
      return 1
    fi
    sleep "${POLL_S:-5}"
  done
  note off >/dev/null
  say "chat is open"
}

case "${1:-}" in
  status)
    echo "language model: $(health)"
    note status
    command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader || true
    ;;
  chat) to_chat ;;
  ingest)
    say "pausing the chat"
    trap 'code=$?; trap - EXIT; docker rm -f rag-gpu-ocr >/dev/null 2>&1 || true; to_chat || code=1; exit $code' EXIT
    trap 'exit 130' INT TERM HUP
    note on >/dev/null
    sleep "${DRAIN_S:-30}"   # answers that already started may finish
    "${DC[@]}" stop worker "$LLM"
    say "reading scans on the GPU"
    read -r -a job <<<"${INGEST_CMD:-python -m app.cli read-scans ${READ_ALL:+--all}}"
    app --name rag-gpu-ocr -e OCR_DEVICE=cuda -e OCR_DTYPE=bfloat16 -e EMBEDDING_DEVICE=cpu -e RERANKER_DEVICE=cpu ${INGEST_VOLUMES:-} api "${job[@]}"
    say "scans are read; the normal worker finishes the documents"
    ;;
  *) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
