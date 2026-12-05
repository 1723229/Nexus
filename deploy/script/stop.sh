#!/bin/bash
# Stop the stack and the sandboxes it started. Data under data/ is kept.
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"

if docker compose version &> /dev/null; then
    COMPOSE=(docker compose)
else
    COMPOSE=(docker-compose)
fi

read -r deployment network < <("${COMPOSE[@]}" config --format json | python3 -c '
import json
import sys
config = json.load(sys.stdin)
print(config["services"]["api"]["environment"]["SANDBOX_DEPLOYMENT"], config["networks"]["sandbox"]["name"])
')

"${COMPOSE[@]}" stop web scheduler worker api
mapfile -t sandboxes < <(docker ps -q --filter "label=nexus.deployment=$deployment" --filter "network=$network")
if ((${#sandboxes[@]})); then
    docker stop -t 30 "${sandboxes[@]}" > /dev/null
fi

"${COMPOSE[@]}" down
