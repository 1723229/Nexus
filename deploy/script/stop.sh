#!/bin/bash
# Stop the stack and the sandboxes it started. Data under data/ is kept.
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"
source "$DEPLOY_DIR/script/deploy-lock.sh"
lock_deploy

if docker compose version &> /dev/null; then
    COMPOSE=(docker compose)
else
    COMPOSE=(docker-compose)
fi

identity="$("${COMPOSE[@]}" config --format json | python3 "$DEPLOY_DIR/script/check-isolation.py" stop)"
read -r deployment network <<< "$identity"

"${COMPOSE[@]}" stop web scheduler worker api
mapfile -t sandboxes < <(docker ps -q --filter "label=nexus.deployment=$deployment" --filter "network=$network")
if ((${#sandboxes[@]})); then
    docker stop -t 30 "${sandboxes[@]}" > /dev/null
fi

"${COMPOSE[@]}" down
