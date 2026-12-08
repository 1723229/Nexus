#!/bin/bash
# Start the stack: prepare the host, build the sandbox image if it is missing, then bring everything up.
#   ./script/start.sh            start, building the API image when needed
#   ./script/start.sh --rebuild  also rebuild the sandbox image
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"

# One local Docker daemon and host filesystem are shared by all Compose projects.
# Keep the check and `compose up` in the same host lock so two starts cannot race.
source "$DEPLOY_DIR/script/deploy-lock.sh"
lock_deploy
"$DEPLOY_DIR/script/init.sh"

if docker compose version &> /dev/null; then
    COMPOSE=(docker compose)
else
    COMPOSE=(docker-compose)
fi

"${COMPOSE[@]}" config --format json | python3 "$DEPLOY_DIR/script/check-isolation.py" start

SANDBOX_IMAGE="$(grep -E '^SANDBOX_IMAGE=' .env | head -1 | cut -d= -f2- | tr -d '\r' || true)"
SANDBOX_IMAGE="${SANDBOX_IMAGE:-nexus-sandbox-base:latest}"
if [ "${1:-}" = "--rebuild" ] || ! docker image inspect "$SANDBOX_IMAGE" &> /dev/null; then
    "$DEPLOY_DIR/images/sandbox/build.sh" "$SANDBOX_IMAGE"
fi

# With a domain the TLS proxy is part of the stack; without one it is not started at all.
NEXUS_DOMAIN="$(grep -E '^NEXUS_DOMAIN=' .env | head -1 | cut -d= -f2- | tr -d '\r' || true)"
PROFILE=()
if [ -n "$NEXUS_DOMAIN" ]; then
    PROFILE=(--profile tls)
fi

"${COMPOSE[@]}" ${PROFILE[@]+"${PROFILE[@]}"} up -d --build
"${COMPOSE[@]}" ${PROFILE[@]+"${PROFILE[@]}"} ps
