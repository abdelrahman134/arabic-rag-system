#!/usr/bin/env bash
# Part B of Phases 34 to 38: proves and tunes the new version on this computer (WSL2 + Docker).
# Ships and documents are tested in the same run. Only the current version is tested.
#
#   scripts/run_on_my_computer.sh            next steps, in order, until something needs you
#   scripts/run_on_my_computer.sh <step>     one step: check backup build test-phase35 heldout
#                                            documents documents38 import-tests tune ocr report rollback
#   scripts/run_on_my_computer.sh status     what is done
#
# A failed step says why and stops. The next run continues there. The script never deploys,
# merges, deletes data or changes the live collection. Results: data/part-b/RESULTS_TO_SEND.md
set -euo pipefail
cd "$(dirname "$0")/.."
STEPS=(check backup build test-phase35 heldout documents documents38 import-tests tune ocr report)
# at least 460 questions of the bank: fewer say too little about a language
W=data/part-b; SMALL="${PART_B_BANK:-460}"; ((SMALL >= 460)) || SMALL=460; LOAD_S="${PART_B_LOAD_SECONDS:-180}"; SOAK_S="${PART_B_SOAK_SECONDS:-3600}"
if [[ -n "${COMPOSE_FILE:-}" ]]; then DC=(docker compose); else DC=(docker compose -f docker-compose.prod.yml); fi
HELP=(python3 eval/phase34/part_b.py)
mkdir -p "$W/done" "$W/logs"
say() { echo "[$(date +%H:%M:%S)] $*"; }
stop() { echo; echo "STOPPED at '$STEP': $*"; echo "Nothing was lost. After fixing it, run the script again."; exit 1; }
is_done() { [[ -f "$W/done/$1" ]]; }
finish() { date -u +%FT%TZ >"$W/done/$1"; say "done: $1"; }
need() { is_done "$1" || stop "step '$1' must be done first"; }
env_value() { sed -n "s/^$1=//p" .env | tail -1 | sed 's/[[:space:]]*#.*//; s/^"//; s/"$//'; }
llm() { local p; p=$(env_value COMPOSE_PROFILES); echo "${p:-vllm}"; }

# a part of a step that is not repeated once it worked; its output goes to a log
once() {
  local name=$1; shift
  is_done "part-$name" && { say "already done: $name"; return 0; }
  say "running: $name (log: $W/logs/$name.log)"
  "$@" >"$W/logs/$name.log" 2>&1 || { tail -5 "$W/logs/$name.log"; stop "$name failed, see $W/logs/$name.log"; }
  finish "part-$name" >/dev/null
}

only_local() {
  "${HELP[@]}" guard .env || stop "a remote model is still configured (listed above). Change it in .env"
}

wait_llm() {
  local id s end=$((SECONDS + ${LLM_START_TIMEOUT:-900}))
  while :; do
    id=$("${DC[@]}" ps -q "$(llm)" | head -1)
    s=$([[ -n "$id" ]] && docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$id" || true)
    [[ "$s" == healthy ]] && return 0
    ((SECONDS < end)) || return 1
    sleep "${POLL_S:-5}"
  done
}

# tests need the GPU memory of the running api, so the application is stopped meanwhile
pause_app() {
  if [[ "${PART_B_YES:-}" != 1 ]]; then
    read -r -p "The application stops during '$STEP' and starts again afterwards. Type YES: " a
    [[ "$a" == YES ]] || stop "you did not confirm"
  fi
  trap 'code=$?; say "starting the application again (same version as before)"; "${DC[@]}" up -d --no-deps "$(llm)" api worker frontend || true; exit $code' EXIT
  trap 'exit 130' INT TERM HUP
  "${DC[@]}" stop frontend api worker
  "${DC[@]}" up -d --no-deps "$(llm)"
  wait_llm || stop "the language model does not start: docker compose -f docker-compose.prod.yml logs --tail 50 $(llm)"
}
resume_app() { trap - EXIT INT TERM HUP; "${DC[@]}" up -d --no-deps "$(llm)" api worker frontend; }

# in_image <image> <source folder> [compose run options --] command...
in_image() {
  local image=$1 src=$2; shift 2
  RAG_BACKEND_IMAGE="$image" "${DC[@]}" run --rm --no-deps -T -v "$PWD/$src/eval:/eval" \
    -v "$PWD/$W/results:/results" -e PYTHONPATH=/app:/ -e ALLOW_REMOTE_MODELS=false "${EXTRA[@]}" api "$@"
}
EXTRA=()

suites() { # <label> <image> <source folder>
  local l=$1 i=$2 s=$3 e=$W/src-$3/eval
  one() { once "$1-$l" in_image "$i" "$W/src-$s" "${@:4}"; cp "$e/$2" "$W/$3__$l.json"; }
  one ssb25 "ssb/results/ssb_eval_$l.json" ssb25 python /eval/ssb/run_ssb_eval.py --label "$l"
  one inventory36 "ssb/results/inventory_eval_$l.json" inventory36 python /eval/ssb/run_inventory_eval.py --label "$l"
  one bank "ssb/question_bank_derived/results/question_bank_$l.json" bank \
    python /eval/ssb/question_bank/run_question_bank_eval.py --dataset /results/bank.jsonl --label "$l"
  "${HELP[@]}" enough "$W/bank__$l.json" "$SMALL" || stop "fewer than $SMALL questions of the bank were scored"
  one documents "phase37/results/doc_$l.json" documents python /eval/phase37/run_document_eval.py \
    --questions /results/documents.jsonl --results "/eval/phase37/results/doc_$l.json" --label "$l"
}

step_check() {
  command -v docker >/dev/null || stop "docker is missing. Start Docker Desktop and turn on WSL integration"
  docker info >/dev/null 2>&1 || stop "docker does not answer. Start Docker Desktop"
  command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null || stop "nvidia-smi finds no GPU. Update the NVIDIA driver in Windows"
  command -v python3 >/dev/null || stop "python3 is missing: sudo apt install python3"
  [[ "$PWD" != *" "* ]] || stop "the folder name contains a space: $PWD"
  [[ -f .env ]] || stop "there is no .env here. Run this in the folder of the installation"
  if [[ "$(env_value ALLOW_REMOTE_MODELS)" != false || "$(env_value LLM_PROVIDER)" == remote ]]; then
    [[ -f "$W/env.before" ]] || { (umask 077; cp .env "$W/env.before"); }
    sed -i -e '/^ALLOW_REMOTE_MODELS=/d' -e 's/^LLM_PROVIDER=.*/LLM_PROVIDER=local/' .env
    echo 'ALLOW_REMOTE_MODELS=false' >>.env
    say "switched .env to the local model (the old file is $W/env.before)"
  fi
  only_local
  local free; free=$(df -Pk . | awk 'NR==2{print int($4/1048576)}')
  ((free >= ${PART_B_MIN_GB:-60})) || stop "only $free GB free; 60 GB are needed"
  "${DC[@]}" config -q || stop "docker compose does not accept the configuration (see above)"
  for f in eval/ssb/questions.jsonl eval/ssb/question_bank_derived/splits/development_questions.jsonl; do
    [[ -f "$f" ]] || stop "$f is missing"
  done
  "${DC[@]}" ps --status running --services | grep -qx api || stop "the application is not running: docker compose -f docker-compose.prod.yml up -d"
  nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader
  finish check
}

step_backup() {
  need check
  local out=data/backups/before-phase34
  if [[ -e "$out" && ! -f "$out/SHA256SUMS" ]]; then out="$out-$(date +%H%M%S)"; fi
  [[ -f "$out/SHA256SUMS" ]] || scripts/backup.sh "$out"
  (cd "$out" && sha256sum --quiet -c SHA256SUMS) || stop "the backup is damaged: $out"
  (umask 077; cp "$W/env.before" "$out/previous.env" 2>/dev/null || cp .env "$out/previous.env")
  local id; id=$("${DC[@]}" ps -q api | head -1)
  docker inspect -f '{{.Image}}' "$id" >"$W/old_image"
  docker tag "$(cat "$W/old_image")" rag-backend:before-phase34
  echo "$out" >"$W/backup_folder"
  finish backup
}

step_build() {
  need backup
  local s=$W/src-p35 f
  if [[ ! -f "$s/.complete" ]]; then
    rm -rf "$s"; mkdir -p "$s"
    git archive HEAD backend frontend eval configs | tar -x -C "$s"
    for f in eval/ssb/*.jsonl; do [[ -e "$s/$f" ]] || cp "$f" "$s/$f"; done   # question files that are not in git
    mkdir -p "$s/eval/ssb/results" "$s/eval/phase37/results"
    chmod -R a+rwX "$s/eval"; touch "$s/.complete"
  fi
  once image-p35 docker build -t rag-backend:p35 "$s/backend"
  once web-p35 docker build -t rag-frontend:p35 "$s/frontend"
  mkdir -p "$W/results"; chmod a+rwX "$W/results"
  "${HELP[@]}" sample eval/ssb/question_bank_derived/splits/development_questions.jsonl "$W/results/bank.jsonl" "$SMALL"
  cp eval/phase37/document_validation_questions_p33.jsonl "$W/results/documents.jsonl"
  finish build
}

step_test-phase35() {
  need build; only_local; pause_app
  suites p35 rag-backend:p35 p35
  once security-p35 in_image rag-backend:p35 "$W/src-p35" python /eval/phase37/run_security_eval.py
  cp "$W/src-p35/eval/phase37/results/security_eval.json" "$W/security__p35.json"
  resume_app
  finish test-phase35
}

# The unopened questions of Phase 35, once. They ask about invented ships, which are put in
# memory: your own tables and documents are neither read nor changed.
step_heldout() {
  need test-phase35; only_local
  (cd "$W/src-p35/eval/phase35" && sha256sum --quiet -c FROZEN.sha256) || stop "a held-out file was changed"
  pause_app
  local part
  for part in everyday hard none; do
    once "heldout-$part" in_image rag-backend:p35 "$W/src-p35" python -m eval.phase35.run --split "$part" \
      --fixture --out "/results/heldout_$part.jsonl" --result "/results/heldout_$part.json"
    cp "$W/results/heldout_$part.json" "$W/heldout-${part}__p35.json"
  done
  resume_app
  finish heldout
}

# Phase 37: 59 questions about ordinary documents, in English and Arabic. The documents are public
# files and invented ones. They get a database, a collection and a folder of their own, next to
# yours: your documents are neither read nor changed.
step_documents() {
  need build; only_local
  (cd "$W/src-p35/eval/documents37" && sha256sum --quiet -c FROZEN.sha256) || stop "the document questions were changed"
  local d=$W/results/documents37 db=rag_documents37 begin
  mkdir -p "$d"; chmod a+rwX "$W/results" "$d"
  once documents-fetch docker run --rm -v "$PWD/$W/src-p35/eval:/eval" -v "$PWD/$d:/data/eval37" \
    -e PYTHONPATH=/app:/ rag-backend:p35 python -m eval.documents37.fetch
  local own="-e POSTGRES_DB=$db -e QDRANT_COLLECTION_ALIAS=chunks37 -e QDRANT_COLLECTION=chunks37_v1 -e STORAGE_ROOT=/results/documents37/storage"
  read -r -a EXTRA <<<"$own"
  once documents-database "${DC[@]}" exec -T postgres sh -c \
    "psql -U \"\$POSTGRES_USER\" -d postgres -tAc \"select 1 from pg_database where datname='$db'\" | grep -q 1 || createdb -U \"\$POSTGRES_USER\" $db"
  once documents-tables in_image rag-backend:p35 "$W/src-p35" python -m app.cli db-upgrade
  # scans and embeddings on the GPU first, then the summaries with the language model
  local set files
  for set in corpus files; do
    files="/results/documents37/files --metadata /results/documents37/ingest.json"
    [[ $set == files ]] || files="/eval/corpus --metadata /eval/corpus/ingest.json"
    JOB_IMAGE=rag-backend:p35 INGEST_CMD="python -m app.cli ingest $files --sync --create-roles" \
      INGEST_VOLUMES="-v $PWD/$W/src-p35/eval:/eval -v $PWD/$W/results:/results -e PYTHONPATH=/app:/ -e ALLOW_REMOTE_MODELS=false -e ENRICH_ENABLED=false $own" \
      once "documents-read-$set" scripts/gpu_mode.sh ingest
  done
  pause_app
  begin=$SECONDS
  if ! is_done part-documents-summaries; then
    once documents-summaries in_image rag-backend:p35 "$W/src-p35" python -m app.cli reprocess
    echo "$((SECONDS - begin)) seconds" >"$W/done/note-documents-summaries"
  fi
  once documents-ships in_image rag-backend:p35 "$W/src-p35" python -m eval.documents37.ships 2500
  once documents-ask in_image rag-backend:p35 "$W/src-p35" python -m eval.documents37.run ask \
    --out /results/documents37/answers.jsonl --minutes 100000
  once documents-score in_image rag-backend:p35 "$W/src-p35" python -m eval.documents37.run score \
    /results/documents37/answers.jsonl --out /results/documents37/scores
  EXTRA=()
  resume_app
  cp "$d"/scores/documents37*__p35.json "$W/"
  finish documents
}

# Phase 38: 94 questions about invented contracts, rules, reports, lists and scanned pages, and how
# exactly 30 scanned pages are read. Again in a database, a collection and a folder of their own.
step_documents38() {
  need build; only_local
  (cd "$W/src-p35/eval/docpack38" && sha256sum --quiet -c FROZEN.sha256) || stop "the document pack was changed"
  local d=$W/results/docpack38 db=rag_docpack38
  mkdir -p "$d"; chmod a+rwX "$W/results" "$d"
  local own="-e POSTGRES_DB=$db -e QDRANT_COLLECTION_ALIAS=chunks38 -e QDRANT_COLLECTION=chunks38_v1 -e STORAGE_ROOT=/results/docpack38/storage"
  local job="-v $PWD/$W/src-p35/eval:/eval -v $PWD/$W/results:/results -e PYTHONPATH=/app:/ -e ALLOW_REMOTE_MODELS=false -e ENRICH_ENABLED=false $own"
  read -r -a EXTRA <<<"$own"
  once docpack38-database "${DC[@]}" exec -T postgres sh -c \
    "psql -U \"\$POSTGRES_USER\" -d postgres -tAc \"select 1 from pg_database where datname='$db'\" | grep -q 1 || createdb -U \"\$POSTGRES_USER\" $db"
  once docpack38-tables in_image rag-backend:p35 "$W/src-p35" python -m app.cli db-upgrade
  JOB_IMAGE=rag-backend:p35 INGEST_CMD="python -m eval.docpack38.read_scans /results/docpack38/scans.jsonl" \
    INGEST_VOLUMES="$job" once docpack38-scans scripts/gpu_mode.sh ingest
  JOB_IMAGE=rag-backend:p35 INGEST_CMD="python -m app.cli ingest /eval/docpack38 --metadata /eval/docpack38/ingest.json --sync --create-roles" \
    INGEST_VOLUMES="$job" once docpack38-read scripts/gpu_mode.sh ingest
  pause_app
  once docpack38-summaries in_image rag-backend:p35 "$W/src-p35" python -m app.cli reprocess
  once docpack38-ask in_image rag-backend:p35 "$W/src-p35" python -m eval.documents37.run ask --set docpack38 \
    --out /results/docpack38/answers.jsonl --minutes 100000
  once docpack38-score in_image rag-backend:p35 "$W/src-p35" python -m eval.documents37.run score --set docpack38 \
    /results/docpack38/answers.jsonl --out /results/docpack38/scores
  once docpack38-scan-score in_image rag-backend:p35 "$W/src-p35" python -m eval.docpack38.score \
    /results/docpack38/scans.jsonl --out /results/docpack38/scores/docpack38-cells__p35.json
  EXTRA=()
  resume_app
  cp "$d"/scores/docpack38*__p35.json "$W/"
  finish documents38
}

watch_gpu() { # <file>: peak memory from now on; sets $GPU_PID
  rm -f "$1"
  "${HELP[@]}" gpu "$1" & GPU_PID=$!
  local n; for n in {1..50}; do [[ -s "$1" ]] && return 0; sleep 0.2; done
}
unwatch_gpu() { kill "$GPU_PID" 2>/dev/null || true; wait "$GPU_PID" 2>/dev/null || true; }

measure() { # <name> <settings> <users> <seconds> <output>
  local name=$1 set=$2 users=$3 secs=$4 out=$5 kv
  EXTRA=(); for kv in $set; do [[ $kv == VLLM_* ]] || EXTRA+=(-e "$kv"); done
  local v=(); for kv in $set; do [[ $kv == VLLM_* ]] && v+=("$kv"); done
  env "${v[@]}" "${DC[@]}" up -d --no-deps "$(llm)"
  wait_llm || return 1
  watch_gpu "$W/peak"
  local ok=0
  in_image rag-backend:p35 "$W/src-p35" python -m eval.phase34.load --questions /results/bank.jsonl \
    --users "$users" --seconds "$secs" --out /results/load.json || ok=1
  unwatch_gpu; EXTRA=()
  ((ok == 0)) || return 1
  cp "$W/results/load.json" "$W/load.new"
  "${HELP[@]}" add "$W/load.new" "$name" "$set" "$W/peak" && mv "$W/load.new" "$out"
}

step_tune() {
  need heldout; only_local; pause_app
  local name set best
  while IFS='|' read -r name set; do
    [[ -z "$name" || "$name" == \#* ]] && continue
    if [[ -f "$W/tune_$name.json" ]]; then say "already measured: $name"; continue; fi
    say "measuring: $name"
    # a setting that does not fit in memory is a result, not a reason to stop
    measure "$name" "$set" 1,10,50 "$LOAD_S" "$W/tune_$name.json" >"$W/logs/tune-$name.log" 2>&1 ||
      { say "does not work here: $name"; echo "$name: did not start or failed" >"$W/done/note-tune-$name"; }
  done <configs/tune_12gb.txt
  best=$("${HELP[@]}" choose "$W") || stop "no setting stays below 11.8 GB without errors. Send me $W/logs"
  say "best: $best"; say "one hour of load with it (memory must stay below 11.8 GB)"
  [[ -f "$W/soak.json" ]] || measure soak "$best" 10 "$SOAK_S" "$W/soak.json" >"$W/logs/soak.log" 2>&1 || stop "the long test failed, see $W/logs/soak.log"
  resume_app
  say "Not applied. To use it, put these in .env: $best"
  finish tune
}

step_ocr() {
  need build; only_local
  once ocr-pages docker run --rm -v "$PWD/$W/src-p35/eval:/eval" -v "$PWD/$W/results:/data/cache/phase34_ocr" \
    -e PYTHONPATH=/app:/ rag-backend:p35 python -m eval.ocr.real_pages fetch --want 70
  if [[ ! -f "$W/ocr.json" ]]; then
    say "the chat shows a maintenance message while pages are read on the GPU"
    watch_gpu "$W/peak-ocr"
    local ok=0
    JOB_IMAGE=rag-backend:p35 INGEST_CMD="python -m eval.ocr.benchmark run --engine nuqta --variant ${PART_B_OCR_VARIANT:-layout}" \
      INGEST_VOLUMES="-v $PWD/$W/src-p35/eval:/eval -v $PWD/$W/results:/data/cache/phase34_ocr -e PYTHONPATH=/app:/" \
      scripts/gpu_mode.sh ingest 2>&1 | tee "$W/logs/ocr.log" || ok=1
    unwatch_gpu
    ((ok == 0)) || stop "reading failed; pages already read are kept. See $W/logs/ocr.log"
    in_image rag-backend:p35 "$W/src-p35" python -m eval.ocr.benchmark report >"$W/logs/ocr-report.log" 2>&1 || stop "see $W/logs/ocr-report.log"
    python3 - "$W" <<'PY'
import json, sys
from pathlib import Path
w = Path(sys.argv[1])
d = {"scores": json.loads((w / "src-p35/eval/reports/phase34/ocr/summary.json").read_text())}
d["peak_vram_mb"] = int((w / "peak-ocr").read_text())
(w / "ocr.json").write_text(json.dumps(d, indent=1))
PY
  fi
  say "Your own scans are not changed. To read them again later, follow the guide."
  finish ocr
}

# Phase 36 with a made-up source: schedule, import, failures, backup; then 1, 5 and 20 million rows.
# Everything happens in new containers and temporary folders: your data is neither read nor changed.
step_import-tests() {
  need build
  local net=part-b-tests s=$W/src-p35 i=rag-backend:p35-tests n
  mkdir -p "$W/results"; chmod a+rwX "$W/results"
  printf 'FROM rag-backend:p35\nUSER root\nRUN uv pip install --python /app/.venv/bin/python pytest==9.2.0 pytest-asyncio==1.5.0\n' >"$W/tests.Dockerfile"
  once image-tests docker build -t "$i" -f "$W/tests.Dockerfile" "$W/results"
  # a database of its own, in a network without a way out; the password protects nothing
  printf 'POSTGRES_HOST=part-b-postgres\nPOSTGRES_USER=rag\nPOSTGRES_DB=rag\nPOSTGRES_PASSWORD=only-for-tests\nAUTH_JWT_SECRET=only-for-tests-only-for-tests-only-for-tests\nAPP_ENV=development\nALLOW_REMOTE_MODELS=false\n' >"$W/tests.env"
  end_tests() { docker rm -f part-b-postgres >/dev/null 2>&1 || true; docker network rm part-b-tests >/dev/null 2>&1 || true; }
  end_tests; trap 'code=$?; end_tests; exit $code' EXIT
  docker network create --internal "$net" >/dev/null
  docker run -d --rm --name part-b-postgres --network "$net" --env-file "$W/tests.env" postgres:16.16-bookworm >/dev/null
  for ((n = 0; n < 60; n++)); do docker exec part-b-postgres pg_isready -qh 127.0.0.1 -U rag && break; sleep 1; done
  fresh() { # command...
    docker run --rm --network "$net" --env-file "$W/tests.env" -v "$PWD/$s:/src" -v "$PWD/$W/tests.env:/src/.env:ro" \
      -v "$PWD/$W/results:/results" -w /src/backend "$i" "$@"
  }
  once import-tests fresh python -m pytest -q -p no:cacheprovider --junitxml /results/import_tests.xml \
    tests/test_ssb_import.py tests/test_ssb_schedule.py tests/test_ssb_import_api.py tests/test_understanding_clock.py
  once import-speed fresh env PYTHONPATH=/src/backend:/src python -m eval.phase36.bench --rows 1 5 20 --during \
    --work /tmp/bench --out /results/import_speed.jsonl
  cp "$W/results/import_speed.jsonl" "$W/results/import_tests.xml" "$W/"
  end_tests; trap - EXIT
  finish import-tests
}

step_report() {
  only_local
  "${HELP[@]}" report "$W" .env || stop "the report was not written (reason above)"
  finish report
  echo "Send me this file: $W/RESULTS_TO_SEND.md"
}

step_rollback() {
  [[ -f "$W/backup_folder" ]] || stop "there is no backup from this script"
  local b; b=$(cat "$W/backup_folder")
  cp .env "$W/env.at-rollback"; chmod 600 "$W/env.at-rollback"
  cp "$b/previous.env" .env
  scripts/gpu_mode.sh chat || true
  "${DC[@]}" up -d --no-deps "$(llm)" api worker frontend
  say "the old settings and the old version are running"
  echo "Your data was not touched. Only if the data itself is wrong, restore the backup. This"
  echo "replaces everything added since then, and asks you before it starts:"
  echo "  scripts/restore.sh $b"
}

exec 9>"$W/lock"; flock -n 9 || { echo "The script is already running."; exit 1; }
# Results of another version are moved aside, never mixed with new ones.
version=$(git rev-parse HEAD:backend HEAD:frontend HEAD:eval HEAD:configs | sha256sum | cut -c1-12)
if is_done build && [[ "$(cat "$W/version" 2>/dev/null)" != "$version" && "${1:-}" != rollback ]]; then
  old="$W/older-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$old/done"
  for f in "$W"/*; do
    case "${f##*/}" in done | logs | lock | env.* | old_image | backup_folder | older-*) ;; *) mv "$f" "$old/" ;; esac
  done
  for f in "$W"/done/*; do case "${f##*/}" in check | backup) ;; *) mv "$f" "$old/done/" ;; esac; done
  say "the program changed since the last run: it is built and tested again (old results: $old)"
fi
echo "$version" >"$W/version"
case "${1:-}" in
  "") for STEP in "${STEPS[@]}"; do is_done "$STEP" || { say "=== $STEP"; "step_$STEP"; }; done; say "all steps are done" ;;
  status) for STEP in "${STEPS[@]}"; do is_done "$STEP" && echo "done     $STEP" || echo "waiting  $STEP"; done ;;
  check | backup | build | test-phase35 | heldout | documents | documents38 | import-tests | tune | ocr | report | rollback) STEP=$1; "step_$1" ;;
  *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
