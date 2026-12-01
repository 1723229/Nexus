#!/usr/bin/env bash
# Back up the database, the .env (SECRET_KEY is in it) and the files under DATA_ROOT.
#   ./scripts/backup.sh [--db-only]
# Keeps the newest BACKUP_KEEP backups (default 7) in $DATA_ROOT/backups.
# The minio and workspaces files are copied while the stack runs, so for a fully consistent copy
# stop the stack first, or use --db-only and snapshot the disk.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

DB_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --db-only) DB_ONLY=1; shift ;;
    -h|--help) sed -n '2,6p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

check_docker
require_env

ROOT=$(env_get DATA_ROOT)
KEEP=$(env_get BACKUP_KEEP)
KEEP=${KEEP:-7}
DEST="$ROOT/backups/$(date +%Y%m%d-%H%M%S)"

OK=0
trap 'if [ "$OK" != 1 ]; then rm -rf "$DEST"; fi' EXIT

mkdir -p "$DEST"
chmod 700 "$DEST"

log "dumping the database"
compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$DEST/postgres.dump"
[ -s "$DEST/postgres.dump" ] || die "the database dump is empty"

install -m 600 "$ENV_FILE" "$DEST/env"

if [ "$DB_ONLY" != 1 ]; then
  log "archiving workspaces and minio data"
  tar -C "$ROOT" -czf "$DEST/files.tar.gz" workspaces minio
fi

OK=1

# Drop the oldest backups beyond the newest KEEP.
ls -1dt "$ROOT"/backups/*/ | tail -n +"$((KEEP + 1))" | xargs -r rm -rf

log "backup written to $DEST (keeping the newest $KEEP)"
