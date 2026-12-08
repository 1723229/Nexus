#!/bin/bash
# Prepare a host for the stack; safe to run again. It
#   1. creates .env from .env.example, and fills the keys, DOCKER_GID and NEXUS_DATA_DIR where empty,
#   2. creates data/postgres, data/redis and data/nexus,
#   3. makes data/nexus writable for the API (uid 999) and the sandboxes (uid 10001).
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DEPLOY_DIR"
source "$DEPLOY_DIR/script/deploy-lock.sh"
lock_deploy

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

# Set KEY to VALUE even if .env already gives it one.
force_env() {
    local key="$1" value="$2"
    if grep -qE "^${key}=" .env; then
        sed -i "s|^${key}=.*|${key}=${value}|" .env
    else
        printf '%s=%s
' "$key" "$value" >> .env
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

# Use explicit bridges outside the LAN ranges; account for every prefix Docker already uses.
python3 "$DEPLOY_DIR/script/select-subnets.py" .env

mkdir -p "$DATA_ROOT/postgres" "$DATA_ROOT/redis" "$DATA_ROOT/nexus"
DOCKER_GID="$(read_env DOCKER_GID)"
chgrp "$DOCKER_GID" "$DATA_ROOT/nexus"
chmod 770 "$DATA_ROOT/nexus"

# With a domain the stack is served over HTTPS through the proxy service, so what depends on that has to agree with it:
# links in emails name the HTTPS origin, the session cookie is marked secure, and the API counts two proxies (the proxy
# service and the web service) when it tells clients apart, or every user shares one rate limit.
DOMAIN="$(read_env NEXUS_DOMAIN)"
if [ -n "$DOMAIN" ]; then
    mkdir -p "$DATA_ROOT/caddy"
    force_env FRONTEND_URL "https://$DOMAIN"
    force_env SESSION_SECURE_COOKIES true
    force_env TRUSTED_PROXY_HOPS 2
    echo "NEXUS_DOMAIN=$DOMAIN: FRONTEND_URL, SESSION_SECURE_COOKIES and TRUSTED_PROXY_HOPS set for HTTPS"
fi

echo "ready: .env written, data under $DATA_ROOT"
