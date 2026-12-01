#!/usr/bin/env bash
# Shared helpers for the deploy scripts. Source it; do not run it.

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$DEPLOY_DIR/.env"

log()  { printf '\033[1;32m[nexus]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[nexus] WARN:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[nexus] ERROR:\033[0m %s\n' "$*" >&2; exit 1; }

need_cmd() { command -v "$1" >/dev/null 2>&1 || die "$1 is required but not installed"; }

check_docker() {
  need_cmd docker
  docker info >/dev/null 2>&1 || die "cannot reach the docker daemon (is it running, and are you root or in the docker group?)"
  docker compose version >/dev/null 2>&1 || die "the docker compose v2 plugin is required"
}

require_env() { [ -f "$ENV_FILE" ] || die "$ENV_FILE not found: run scripts/install.sh first"; }

# Every compose call goes through here, so the project directory and .env are always the same.
compose() { docker compose --project-directory "$DEPLOY_DIR" -f "$DEPLOY_DIR/docker-compose.yml" "$@"; }

# Value of KEY in .env, empty when unset. The file is parsed, never sourced.
env_get() {
  grep -E "^$1=" "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '\r' || true
}

# Set KEY=VALUE in .env, replacing an existing line or appending one.
env_set() {
  local key="$1" value="$2" escaped
  escaped=$(printf '%s' "$value" | sed -e 's/[\\&|]/\\&/g')
  if grep -qE "^${key}=" "$ENV_FILE"; then
    sed -i "s|^${key}=.*|${key}=${escaped}|" "$ENV_FILE"
  else
    printf '%s=%s\n' "$key" "$value" >> "$ENV_FILE"
  fi
}

# A 64-character hex SECRET_KEY. The startup validator refuses a key with 8 digits in a row, so
# draw again until there are none (about 1 key in 12 million needs it).
secret_key() {
  local key
  while :; do
    key=$(openssl rand -hex 32)
    if ! printf '%s' "$key" | grep -qE '[0-9]{8}'; then
      printf '%s' "$key"
      return 0
    fi
  done
}

# Wait until the api answers /health/ready. Returns 1 on timeout.
wait_ready() {
  local tries="${1:-60}" i
  for ((i = 1; i <= tries; i++)); do
    if compose exec -T api python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health/ready').read()" >/dev/null 2>&1; then
      return 0
    fi
    sleep 5
  done
  return 1
}
