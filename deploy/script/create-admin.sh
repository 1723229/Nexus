#!/usr/bin/env bash
# Create the first platform administrator in the running stack.
# Usage: ADMIN_NAME=... ADMIN_EMAIL=... ADMIN_USERNAME=... ADMIN_PASSWORD=... ./script/create-admin.sh
set -euo pipefail

cd "$(dirname "$0")/.."

for name in ADMIN_NAME ADMIN_EMAIL ADMIN_USERNAME ADMIN_PASSWORD; do
  if [ -z "${!name:-}" ]; then
    echo "Set $name in the environment first." >&2
    exit 1
  fi
done

# "-e NAME" with no value passes the caller's variable, so the password is not on the command line.
docker compose exec -T -w /app \
  -e ADMIN_NAME -e ADMIN_EMAIL -e ADMIN_USERNAME -e ADMIN_PASSWORD \
  api python scripts/create_first_superuser.py
