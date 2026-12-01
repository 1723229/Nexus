#!/usr/bin/env bash
# Update a running install to a new image tag.
#   ./scripts/update.sh <tag> [--no-backup]
# Order: back up, remember the current tag, pull, migrate, recreate, wait for /health/ready.
# A failed pull or migration leaves the old version serving. A failed health check switches back
# to the previous tag; the database is NOT rolled back, because a migration may not be reversible.
# If the old code cannot run on the migrated schema, restore the backup this script printed.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

NEW_TAG=""; BACKUP=1
while [ $# -gt 0 ]; do
  case "$1" in
    --no-backup) BACKUP=0; shift ;;
    -h|--help) sed -n '2,7p' "${BASH_SOURCE[0]}"; exit 0 ;;
    -*) die "unknown argument: $1" ;;
    *) NEW_TAG="$1"; shift ;;
  esac
done
[ -n "$NEW_TAG" ] || die "usage: update.sh <tag> [--no-backup]"

check_docker
require_env

ROOT=$(env_get DATA_ROOT)
OLD_TAG=$(env_get IMAGE_TAG)
[ "$NEW_TAG" != "$OLD_TAG" ] || warn "already on $NEW_TAG: pulling again and recreating anyway"

if [ "$BACKUP" = 1 ]; then
  "$DEPLOY_DIR/scripts/backup.sh" || die "the backup failed: nothing was changed"
  LATEST=$(ls -1dt "$ROOT"/backups/*/ | head -n 1)
  log "rollback point for the data: ${LATEST%/}"
fi

echo "$OLD_TAG" > "$ROOT/config/previous_tag"

env_set IMAGE_TAG "$NEW_TAG"
log "pulling $NEW_TAG"
if ! compose --profile migrate pull; then
  env_set IMAGE_TAG "$OLD_TAG"
  die "pull failed: still on $OLD_TAG"
fi

log "running database migrations"
if ! compose --profile migrate run --rm migrate; then
  env_set IMAGE_TAG "$OLD_TAG"
  die "migration failed: the old version is still serving on the old schema"
fi

log "recreating the stack on $NEW_TAG"
compose up -d --remove-orphans

if wait_ready 60; then
  install -m 600 "$ENV_FILE" "$ROOT/config/env.backup"
  log "updated $OLD_TAG -> $NEW_TAG"
  exit 0
fi

warn "the api did not become ready on $NEW_TAG: switching back to $OLD_TAG"
compose logs --tail 50 api || true
env_set IMAGE_TAG "$OLD_TAG"
compose up -d --remove-orphans
if wait_ready 60; then
  warn "back on $OLD_TAG. The database was migrated by $NEW_TAG and not rolled back."
else
  warn "$OLD_TAG is not ready either: its code may not fit the migrated schema."
  warn "restore the backup with: scripts/restore.sh <backup-dir>"
fi
exit 1
