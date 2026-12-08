#!/bin/bash
# Upgrade to the code in this checkout: back up, rebuild every image, run the migration, start, and wait until the API
# is ready. Pull or check out the new revision first; this script does not touch git.
#   bash script/upgrade.sh                  upgrade
#   bash script/upgrade.sh --no-backup      skip the backup (you took one yourself)
#   bash script/upgrade.sh /mnt/backups     keep the backup there
#
# If the new revision does not become ready the script says so and exits 1 with the stack as it is, so the logs can be
# read. It never rolls the database back on its own: a migration that ran cannot be assumed reversible. Going back
# means restoring the backup it made, which is why it makes one first. See "Going back" in README.md.
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"

BACKUP=1
BACKUP_DIR=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --no-backup) BACKUP=0; shift ;;
        -*) echo "unknown option $1" >&2; exit 2 ;;
        *) BACKUP_DIR="$1"; shift ;;
    esac
done

if docker compose version &> /dev/null; then COMPOSE=(docker compose); else COMPOSE=(docker-compose); fi
read_env() { grep -E "^$1=" .env | head -1 | cut -d= -f2- | tr -d '\r' || true; }

source "$DEPLOY_DIR/script/deploy-lock.sh"
lock_deploy
"$DEPLOY_DIR/script/init.sh" > /dev/null

if [ "$BACKUP" = 1 ]; then
    echo "== backing up first"
    bash "$DEPLOY_DIR/script/backup.sh" ${BACKUP_DIR:+"$BACKUP_DIR"} | tail -3
    # backup.sh brought the old revision back up; the upgrade replaces it next.
fi

"${COMPOSE[@]}" config --format json | python3 "$DEPLOY_DIR/script/check-isolation.py" start

echo "== rebuilding the sandbox image"
SANDBOX_IMAGE="$(read_env SANDBOX_IMAGE)"
SANDBOX_IMAGE="${SANDBOX_IMAGE:-nexus-sandbox-base:latest}"
"$DEPLOY_DIR/images/sandbox/build.sh" "$SANDBOX_IMAGE" > /dev/null

sessions="$(read_env NEXUS_DATA_DIR)/sessions"
if [ -d "$sessions" ]; then
    docker run --rm -i --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
        --user 10001:10001 --group-add "$(read_env DOCKER_GID)" \
        --mount "type=bind,src=$sessions,dst=/sessions" \
        --entrypoint python "$SANDBOX_IMAGE" - /sessions < "$DEPLOY_DIR/script/share-event-history.py"
fi

echo "== rebuilding and starting (the migration runs before the API)"
"${COMPOSE[@]}" up -d --build

PORT="$(read_env API_PORT)"
PORT="${PORT:-8000}"
echo "== waiting for the API to be ready"
ready=""
for _ in $(seq 1 60); do
    if [ "$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health/ready")" = 200 ]; then
        ready=1
        break
    fi
    sleep 3
done

if [ -z "$ready" ]; then
    echo "the API did not become ready within 3 minutes. State and recent logs:" >&2
    "${COMPOSE[@]}" ps -a >&2
    "${COMPOSE[@]}" logs --tail 40 migrate api >&2
    echo "To go back, restore the backup taken above (README.md, Going back)." >&2
    exit 1
fi

echo "== upgraded"
"${COMPOSE[@]}" ps
revision="$("${COMPOSE[@]}" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -c "select version_num from alembic_version"' 2> /dev/null | tr -d '\r' || true)"
migrate_state="$("${COMPOSE[@]}" ps -a --format '{{.Status}}' migrate 2> /dev/null | head -1)"
echo "database revision: ${revision:-unknown} (migrate: ${migrate_state:-unknown})"
