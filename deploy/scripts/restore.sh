#!/usr/bin/env bash
# Restore a backup made by backup.sh onto this host.
#   ./scripts/restore.sh <backup-dir> [--yes]
# The database is replaced. Files in the backup are extracted over DATA_ROOT; files that are not in
# it are left alone. Only SECRET_KEY is taken from the backup's .env: the stored provider
# credentials are encrypted with it, while the other passwords belong to this host's own containers.
# On a new host run install.sh first, then this.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

SRC=""; ASSUME_YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) ASSUME_YES=1; shift ;;
    -h|--help) sed -n '2,7p' "${BASH_SOURCE[0]}"; exit 0 ;;
    -*) die "unknown argument: $1" ;;
    *) SRC="${1%/}"; shift ;;
  esac
done

[ -n "$SRC" ] || die "usage: restore.sh <backup-dir> [--yes]"
[ -f "$SRC/postgres.dump" ] || die "$SRC/postgres.dump not found"
[ -f "$SRC/env" ] || die "$SRC/env not found"

check_docker
require_env

ROOT=$(env_get DATA_ROOT)
app_uid=$(env_get APP_UID)
app_gid=$(env_get APP_GID)

# Check the key before touching anything.
BACKUP_KEY=$(grep -E '^SECRET_KEY=' "$SRC/env" | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)
[ -n "$BACKUP_KEY" ] || die "no SECRET_KEY in $SRC/env"

if [ "$ASSUME_YES" != 1 ]; then
  read -r -p "This replaces the database on this host with $SRC. Type yes to continue: " answer
  [ "$answer" = yes ] || die "aborted"
fi

log "stopping the application"
compose stop web api worker scheduler
compose up -d --wait postgres

log "restoring the database"
compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < "$SRC/postgres.dump" || die "pg_restore failed"

if [ "$BACKUP_KEY" != "$(env_get SECRET_KEY)" ]; then
  cp -p "$ENV_FILE" "$ENV_FILE.pre-restore"
  env_set SECRET_KEY "$BACKUP_KEY"
  log "SECRET_KEY replaced with the backup's; the previous .env is kept as $ENV_FILE.pre-restore"
fi

if [ -f "$SRC/files.tar.gz" ]; then
  log "restoring workspaces and minio data"
  compose stop minio
  tar -C "$ROOT" -xzf "$SRC/files.tar.gz"
  chown -R "$app_uid:$app_gid" "$ROOT/workspaces"
fi

log "starting the stack"
compose up -d --force-recreate

if ! wait_ready 60; then
  compose ps
  compose logs --tail 50 api || true
  die "the api did not become ready after the restore"
fi

log "restore complete"
