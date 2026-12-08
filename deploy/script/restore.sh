#!/bin/bash
# Restore a backup made by backup.sh onto this deployment.
#   bash script/restore.sh backups/nexus-20261205-120000.tar.gz
#
# It stops the stack, moves the current .env and data/ aside (never deletes them), unpacks the backup in their place
# with owners and modes as they were, and starts the stack. Nothing is lost if the backup turns out to be wrong: the
# moved-aside copies are named in the last line.
#
# Restore with the images the backup was made with. Data written by a newer revision may not open in an older one.
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"

ARCHIVE="${1:?usage: restore.sh <backup.tar.gz>}"
[ -f "$ARCHIVE" ] || { echo "no such file: $ARCHIVE" >&2; exit 1; }
ARCHIVE="$(cd "$(dirname "$ARCHIVE")" && pwd)/$(basename "$ARCHIVE")"
[ "$(id -u)" = 0 ] || { echo "restore as root: it has to give files back to the users that owned them" >&2; exit 1; }

if docker compose version &> /dev/null; then COMPOSE=(docker compose); else COMPOSE=(docker-compose); fi

source "$DEPLOY_DIR/script/deploy-lock.sh"
lock_deploy
"${COMPOSE[@]}" config --format json | python3 "$DEPLOY_DIR/script/check-isolation.py" start

echo "checking the archive"
tar -tzf "$ARCHIVE" > /dev/null
entries="$(tar -tzf "$ARCHIVE")"
grep -qx '\.env' <<< "$entries" || { echo "the archive has no .env: it is not a backup made by backup.sh" >&2; exit 1; }
DATA_NAME="$(grep -v '^\.env$' <<< "$entries" | head -1 | cut -d/ -f1)"
[ "$DATA_NAME" = data ] || { echo "the archive's data directory is '$DATA_NAME', expected 'data'" >&2; exit 1; }

ARCHIVED_ENV="$(mktemp)"
trap 'rm -f -- "$ARCHIVED_ENV"' EXIT
tar -xOzf "$ARCHIVE" .env > "$ARCHIVED_ENV"
python3 "$DEPLOY_DIR/script/select-subnets.py" "$ARCHIVED_ENV"
"${COMPOSE[@]}" --env-file "$ARCHIVED_ENV" config --format json | python3 "$DEPLOY_DIR/script/check-isolation.py" restore

VOLUME_DIR="$(grep -E '^DOCKER_VOLUME_DIRECTORY=' .env 2> /dev/null | head -1 | cut -d= -f2- | tr -d '\r' || true)"
PARENT="$(cd "${VOLUME_DIR:-.}" && pwd)"
ASIDE="restored-over-$(date +%Y%m%d-%H%M%S)"

echo "stopping the stack"
"$DEPLOY_DIR/script/stop.sh" > /dev/null

mkdir -p "$DEPLOY_DIR/$ASIDE"
[ -f .env ] && mv .env "$DEPLOY_DIR/$ASIDE/.env"
[ -d "$PARENT/data" ] && mv "$PARENT/data" "$DEPLOY_DIR/$ASIDE/data"

echo "unpacking"
install -m 600 "$ARCHIVED_ENV" "$DEPLOY_DIR/.env"
tar --numeric-owner -xzf "$ARCHIVE" -C "$PARENT" data

echo "starting"
"${COMPOSE[@]}" config --format json | python3 "$DEPLOY_DIR/script/check-isolation.py" start
"${COMPOSE[@]}" up -d

echo "restored from $ARCHIVE. What was here before is in $DEPLOY_DIR/$ASIDE"
echo "Check /health/ready, sign in, reopen a conversation and read its history before deleting that directory."
