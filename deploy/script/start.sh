#!/bin/bash
# Start the stack: prepare the host, build the sandbox image if it is missing, then bring everything up.
#   ./script/start.sh            start, building the API image when needed
#   ./script/start.sh --rebuild  also rebuild the sandbox image
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"

"$DEPLOY_DIR/script/init.sh"

if docker compose version &> /dev/null; then
    COMPOSE=(docker compose)
else
    COMPOSE=(docker-compose)
fi

SANDBOX_IMAGE="$(grep -E '^SANDBOX_IMAGE=' .env | head -1 | cut -d= -f2- | tr -d '\r' || true)"
SANDBOX_IMAGE="${SANDBOX_IMAGE:-nexus-sandbox-base:latest}"
if [ "${1:-}" = "--rebuild" ] || ! docker image inspect "$SANDBOX_IMAGE" &> /dev/null; then
    "$DEPLOY_DIR/images/sandbox/build.sh" "$SANDBOX_IMAGE"
fi

"${COMPOSE[@]}" up -d --build
"${COMPOSE[@]}" ps
