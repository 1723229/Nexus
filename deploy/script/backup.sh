#!/bin/bash
# Cold backup: stop the stack, archive .env and data/ with numeric owners and modes kept, start it again.
#   bash script/backup.sh                 write backups/nexus-<time>.tar.gz next to the data
#   bash script/backup.sh /mnt/backups    write it there instead
#   bash script/backup.sh --keep 7        also delete all but the 7 newest backups in that directory
#
# The archive holds SECRET_KEY, which opens every sealed value in it: keep it where only the operator can read it, and
# encrypt it if it leaves the host. Needs root, or an account that can read every file under data/ (the sandboxes
# write files only their own user can read).
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"

TARGET="$DEPLOY_DIR/backups"
KEEP=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --keep) KEEP="${2:?--keep needs a number}"; shift 2 ;;
        -*) echo "unknown option $1" >&2; exit 2 ;;
        *) TARGET="$1"; shift ;;
    esac
done

[ -f .env ] || { echo "no .env here: nothing to back up" >&2; exit 1; }
if docker compose version &> /dev/null; then COMPOSE=(docker compose); else COMPOSE=(docker-compose); fi

source "$DEPLOY_DIR/script/deploy-lock.sh"
lock_deploy
"${COMPOSE[@]}" config --format json | python3 "$DEPLOY_DIR/script/check-isolation.py" start

VOLUME_DIR="$(grep -E '^DOCKER_VOLUME_DIRECTORY=' .env | head -1 | cut -d= -f2- | tr -d '\r' || true)"
DATA="$(cd "${VOLUME_DIR:-.}/data" && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$TARGET"
ARCHIVE="$(cd "$TARGET" && pwd)/nexus-$STAMP.tar.gz"

# Said up front so a failure part way leaves the stack as it was found, not stopped.
WAS_RUNNING="$("${COMPOSE[@]}" ps -q 2> /dev/null | wc -l | tr -d ' ')"
restart() { [ "$WAS_RUNNING" -gt 0 ] && "${COMPOSE[@]}" up -d > /dev/null; }
trap restart EXIT

echo "stopping the stack (writes to PostgreSQL, Redis and the agent runtime are flushed)"
"$DEPLOY_DIR/script/stop.sh" > /dev/null

echo "archiving $DATA and .env"
umask 077
# .env and data/ are each stored relative to their own directory, so data/ may live anywhere (DOCKER_VOLUME_DIRECTORY).
tar --numeric-owner -czf "$ARCHIVE" -C "$DEPLOY_DIR" .env -C "$(dirname "$DATA")" "$(basename "$DATA")"

echo "checking the archive reads back"
tar -tzf "$ARCHIVE" > /dev/null
echo "$(tar -tzf "$ARCHIVE" | wc -l) entries, $(du -h "$ARCHIVE" | cut -f1): $ARCHIVE"

if [ -n "$KEEP" ]; then
    # Newest first; everything after the first $KEEP goes.
    ls -1t "$TARGET"/nexus-*.tar.gz 2> /dev/null | tail -n +"$((KEEP + 1))" | while read -r old; do
        echo "removing old backup $old"
        rm -f -- "$old"
    done
fi

echo "done; the stack is starting again"
