#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh into this installation.
#
#   scripts/restore.sh data/backups/20261201-023000 [--yes]
#
# REPLACES the current database, vector collections and document storage. Steps: verify
# checksums -> stop api/worker/frontend -> restore PostgreSQL -> restore storage ->
# start api -> recover Qdrant collections and aliases -> start everything -> doctor.
# The backup's .env is NOT copied over the current one (compare them by hand; the
# POSTGRES_PASSWORD of the running database is kept).
set -euo pipefail
cd "$(dirname "$0")/.."
SRC="${1:?usage: scripts/restore.sh <backup-folder> [--yes]}"
# COMPOSE_FILE (docker's own variable, may list several files) wins over the default
if [[ -n "${COMPOSE_FILE:-}" ]]; then COMPOSE=(docker compose); else COMPOSE=(docker compose -f docker-compose.prod.yml); fi
( cd "$SRC" && sha256sum --quiet -c SHA256SUMS ) || { echo "checksum mismatch: backup damaged" >&2; exit 1; }
if [[ "${2:-}" != "--yes" ]]; then
  read -r -p "This replaces ALL current data with $SRC. Type RESTORE to continue: " ans
  [[ "$ans" == RESTORE ]] || exit 1
fi

echo "1/5 stop the application"
"${COMPOSE[@]}" stop frontend api worker ssb-scheduler

echo "2/5 PostgreSQL"
"${COMPOSE[@]}" exec -T postgres sh -c 'dropdb -U "$POSTGRES_USER" --if-exists --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
"${COMPOSE[@]}" exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < "$SRC/postgres.dump"

echo "3/5 document storage"
rm -rf data/storage.restoring && mkdir -p data/storage.restoring
tar -C data/storage.restoring -xf "$SRC/storage.tar"
if [[ -f "$SRC/ssb_store.json" ]]; then
  python3 scripts/ssb_store_backup.py restore "$SRC/ssb_store.json" "$(dirname "$SRC")/ssb-files" data/storage.restoring/storage/ssb_store
fi
rm -rf data/storage.old && mv data/storage data/storage.old && mv data/storage.restoring/storage data/storage
rmdir data/storage.restoring

echo "4/5 Qdrant"
python3 - "$SRC" <<'PY'
import json, shutil, sys
from pathlib import Path
src = Path(sys.argv[1])
meta = json.loads((src / "qdrant_backup.json").read_text())
for col, snap in meta["collections"].items():
    dst = Path("data/qdrant-snapshots") / col
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / "qdrant" / col / snap, dst / snap)
PY
"${COMPOSE[@]}" up -d --no-deps api
"${COMPOSE[@]}" exec -T api sh -c 'mkdir -p /tmp/qrestore && cat > /tmp/qrestore/qdrant_backup.json' < "$SRC/qdrant_backup.json"
"${COMPOSE[@]}" exec -T api python -m app.cli qdrant-restore /tmp/qrestore

echo "5/5 start and check"
"${COMPOSE[@]}" up -d
"${COMPOSE[@]}" exec -T api python -m app.cli doctor || true
echo "restored from $SRC. The previous storage is in data/storage.old (delete it once checked)."
