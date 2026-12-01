#!/usr/bin/env bash
# One-shot install on a new Linux host. Safe to run again: an existing .env is kept, so the
# generated secrets never change, and the first-user seeding runs only once.
#
#   ./scripts/install.sh [--url https://nexus.example.com] [--environment staging|production]
#                        [--registry harbor.example.com] [--namespace nexus] [--tag 0.1.0]
#
# Registry login: export REGISTRY_USER and REGISTRY_PASSWORD first, or run docker login yourself.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

URL=""; ENVIRONMENT_ARG=""; REGISTRY_ARG=""; NAMESPACE_ARG=""; TAG_ARG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --url) URL="${2:?--url needs a value}"; shift 2 ;;
    --environment) ENVIRONMENT_ARG="${2:?--environment needs a value}"; shift 2 ;;
    --registry) REGISTRY_ARG="${2:?--registry needs a value}"; shift 2 ;;
    --namespace) NAMESPACE_ARG="${2:?--namespace needs a value}"; shift 2 ;;
    --tag) TAG_ARG="${2:?--tag needs a value}"; shift 2 ;;
    -h|--help) sed -n '2,8p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

create_env() {
  [ -f "$DEPLOY_DIR/.env.example" ] || die ".env.example is missing"
  cp "$DEPLOY_DIR/.env.example" "$ENV_FILE"
  chmod 600 "$ENV_FILE"

  local redis minio
  redis=$(openssl rand -hex 16)
  minio=$(openssl rand -hex 16)
  env_set SECRET_KEY "$(secret_key)"
  env_set POSTGRES_PASSWORD "$(openssl rand -hex 16)"
  env_set REDIS_PASSWORD "$redis"
  env_set CACHE_REDIS_PASSWORD "$redis"
  env_set RATE_LIMITER_REDIS_PASSWORD "$redis"
  env_set TASKIQ_REDIS_PASSWORD "$redis"
  env_set MINIO_ROOT_PASSWORD "$minio"
  env_set OBJECT_STORAGE_ACCESS_KEY "$(env_get MINIO_ROOT_USER)"
  env_set OBJECT_STORAGE_SECRET_KEY "$minio"
  # The password policy wants upper case, lower case, a digit and a special character.
  env_set ADMIN_PASSWORD "$(openssl rand -hex 12)Aa1!"

  if grep -nE '__[A-Z_]+__' "$ENV_FILE"; then
    die "placeholders are left in .env (listed above)"
  fi
  log "created $ENV_FILE with generated secrets"
}

apply_options() {
  if [ -n "$REGISTRY_ARG" ]; then env_set REGISTRY "$REGISTRY_ARG"; fi
  if [ -n "$NAMESPACE_ARG" ]; then env_set IMAGE_NAMESPACE "$NAMESPACE_ARG"; fi
  if [ -n "$TAG_ARG" ]; then env_set IMAGE_TAG "$TAG_ARG"; fi
  if [ -n "$ENVIRONMENT_ARG" ]; then env_set ENVIRONMENT "$ENVIRONMENT_ARG"; fi
  if [ -n "$URL" ]; then
    URL="${URL%/}"
    env_set PUBLIC_URL "$URL"
    env_set FRONTEND_URL "$URL"
    env_set CORS_ORIGINS "$URL"
    env_set OAUTH_REDIRECT_BASE_URL "$URL"
    case "$URL" in
      https://*) env_set SESSION_SECURE_COOKIES true ;;
      *) env_set SESSION_SECURE_COOKIES false ;;
    esac
  fi
  if [ "$(env_get ENVIRONMENT)" = "production" ]; then
    case "$(env_get FRONTEND_URL)" in
      https://*) ;;
      *) die "ENVIRONMENT=production needs a https FRONTEND_URL: pass --url https://your.domain, or use --environment staging" ;;
    esac
  fi
  if [ "$(env_get REGISTRY)" = "harbor.example.com" ]; then
    die "REGISTRY is still the example value: pass --registry or edit $ENV_FILE"
  fi
}

prepare_data_dirs() {
  local root uid gid d
  root=$(env_get DATA_ROOT); uid=$(env_get APP_UID); gid=$(env_get APP_GID)
  mkdir -p "$root" || die "cannot create $root: run as root, or create it and chown it first"
  for d in postgres redis minio workspaces logs backups config; do
    mkdir -p "$root/$d"
  done
  # Only the directories the api, worker and scheduler write to belong to the app user; the
  # database images take ownership of their own.
  chown "$uid:$gid" "$root/workspaces" "$root/logs" || die "cannot chown the data directories: run as root"
  chmod 700 "$root/backups" "$root/config"
  log "data directories ready under $root"
}

registry_login() {
  if [ -n "${REGISTRY_USER:-}" ] && [ -n "${REGISTRY_PASSWORD:-}" ]; then
    printf '%s' "$REGISTRY_PASSWORD" | docker login "$(env_get REGISTRY)" -u "$REGISTRY_USER" --password-stdin >/dev/null
    log "logged in to $(env_get REGISTRY)"
  fi
}

need_cmd openssl
check_docker

if [ ! -f "$ENV_FILE" ]; then
  create_env
else
  log "keeping the existing .env"
fi
apply_options
prepare_data_dirs
registry_login

ROOT=$(env_get DATA_ROOT)

log "pulling images"
compose --profile migrate pull

log "starting postgres, redis and minio"
compose up -d --wait postgres redis minio

log "running database migrations"
compose --profile migrate run --rm migrate

if [ ! -f "$ROOT/config/.initialized" ]; then
  log "seeding the default tier and the first administrator"
  compose run --rm --no-deps api python -m scripts.setup_initial_data
  compose run --rm --no-deps api python -m scripts.create_first_tier
  compose run --rm --no-deps api python -m scripts.create_first_superuser
  touch "$ROOT/config/.initialized"
fi

log "starting the stack"
compose up -d

log "waiting for /health/ready"
if ! wait_ready 60; then
  compose ps
  compose logs --tail 50 api || true
  die "the api did not become ready within 5 minutes"
fi

# SECRET_KEY encrypts the stored provider credentials; keep a copy next to the data.
install -m 600 "$ENV_FILE" "$ROOT/config/env.backup"

log "done: $(env_get PUBLIC_URL)"
log "administrator: $(env_get ADMIN_USERNAME) (the password is ADMIN_PASSWORD in $ENV_FILE)"
log "keep $ENV_FILE safe: losing SECRET_KEY makes the stored provider credentials unreadable"
