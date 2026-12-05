#!/bin/bash
# Prepare a host for the stack; safe to run again. It
#   1. creates .env from .env.example, and fills the keys, DOCKER_GID and NEXUS_DATA_DIR where empty,
#   2. creates data/postgres, data/redis and data/nexus,
#   3. makes data/nexus writable for the API (uid 999) and the sandboxes (uid 10001).
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"

[ -f .env ] || install -m 600 .env.example .env
chmod 600 .env

# Set KEY to VALUE unless .env already gives it a value.
set_env() {
    local key="$1" value="$2"
    if grep -qE "^${key}=.+" .env; then
        return
    fi
    if grep -qE "^${key}=" .env; then
        sed -i "s|^${key}=.*|${key}=${value}|" .env
    else
        printf '%s=%s\n' "$key" "$value" >> .env
    fi
}

read_env() { grep -E "^$1=" .env | head -1 | cut -d= -f2- | tr -d '\r' || true; }

random() { head -c 48 /dev/urandom | base64 | tr -d '/+=\n' | head -c 64; }

VOLUME_DIR="$(read_env DOCKER_VOLUME_DIRECTORY)"
VOLUME_DIR="${VOLUME_DIR:-.}"
mkdir -p "$VOLUME_DIR/data"
DATA_ROOT="$(cd "$VOLUME_DIR/data" && pwd)"

set_env SECRET_KEY "$(random)"
set_env POSTGRES_PASSWORD "$(random)"
set_env DOCKER_GID "$(stat -c %g /var/run/docker.sock)"
set_env NEXUS_DATA_DIR "$DATA_ROOT/nexus"

mkdir -p "$DATA_ROOT/postgres" "$DATA_ROOT/redis" "$DATA_ROOT/nexus"
DOCKER_GID="$(read_env DOCKER_GID)"
chgrp "$DOCKER_GID" "$DATA_ROOT/nexus"
chmod 770 "$DATA_ROOT/nexus"

echo "ready: .env written, data under $DATA_ROOT"
