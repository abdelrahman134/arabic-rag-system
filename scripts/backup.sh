#!/usr/bin/env bash
# Backup: PostgreSQL dump + Qdrant snapshots (+ aliases) + document storage + settings.
#
#   scripts/backup.sh [target-folder]        (default: data/backups/<timestamp>)
#
# Runs while the system is up (pg_dump is consistent; Qdrant snapshots are taken per
# collection). Documents uploaded during the backup may be in one part and not another:
# run it at a quiet time (cron, e.g. 02:30) or stop the worker first. Models are not
# backed up (they come from the offline bundle). The folder contains .env (secrets): keep
# backups on encrypted, access-controlled storage. Restore: scripts/restore.sh <folder>.
set -euo pipefail
cd "$(dirname "$0")/.."
# COMPOSE_FILE (docker's own variable, may list several files) wins over the default
if [[ -n "${COMPOSE_FILE:-}" ]]; then COMPOSE=(docker compose); else COMPOSE=(docker compose -f docker-compose.prod.yml); fi
TS=$(date +%Y%m%d-%H%M%S)
OUT="${1:-data/backups/$TS}"
mkdir -p "$OUT"
echo "backup -> $OUT"

echo "1/4 PostgreSQL"
"${COMPOSE[@]}" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$OUT/postgres.dump"

echo "2/4 Qdrant snapshots"
"${COMPOSE[@]}" exec -T api python -m app.cli qdrant-snapshot /tmp/qbackup >/dev/null
"${COMPOSE[@]}" exec -T api cat /tmp/qbackup/qdrant_backup.json > "$OUT/qdrant_backup.json"
mkdir -p "$OUT/qdrant"
python3 - "$OUT" <<'PY'
import json, shutil, sys
from pathlib import Path
out = Path(sys.argv[1])
meta = json.loads((out / "qdrant_backup.json").read_text())
for col, snap in meta["collections"].items():
    src = Path("data/qdrant-snapshots") / col / snap
    (out / "qdrant" / col).mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, out / "qdrant" / col / snap)
    src.unlink()  # keep the server's snapshot folder small
    print(f"  {col}: {snap} ({src.name})")
PY

echo "3/4 Document storage (originals, page images, extracted tables)"
tar -C data --exclude=storage/ssb_store --exclude='storage/ssb_store.*' -cf "$OUT/storage.tar" storage
# The imported vessel data only grows: each of its files is copied once, to a folder that all
# backups next to each other share. Keep "ssb-files" together with the backups.
if [[ -d data/storage/ssb_store ]]; then
  python3 scripts/ssb_store_backup.py save data/storage/ssb_store "$(dirname "$OUT")/ssb-files" "$OUT/ssb_store.json"
fi

echo "4/4 Settings"
cp .env "$OUT/env"
cp -r data/tls "$OUT/tls"
( cd "$OUT" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS )
chmod -R go-rwx "$OUT"
du -sh "$OUT"
echo "done. Verify later with: (cd $OUT && sha256sum -c SHA256SUMS)"
