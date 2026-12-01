#!/usr/bin/env bash
# Build the three images and push them to the private registry. Run it on a build machine, not on
# the server, from anywhere inside the repository.
#   REGISTRY=harbor.example.com IMAGE_NAMESPACE=nexus ./deploy/scripts/build-push.sh 0.1.0 [--no-push]
# Login first: docker login $REGISTRY
#   api          backend/Dockerfile, stage prod    (api, worker and scheduler)
#   api-migrate  backend/Dockerfile, stage migrate (alembic upgrade head)
#   web          deploy/frontend/Dockerfile        (frontend build served by nginx)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

TAG=""; PUSH=1
while [ $# -gt 0 ]; do
  case "$1" in
    --no-push) PUSH=0; shift ;;
    -h|--help) sed -n '2,8p' "${BASH_SOURCE[0]}"; exit 0 ;;
    -*) echo "unknown argument: $1" >&2; exit 1 ;;
    *) TAG="$1"; shift ;;
  esac
done

: "${REGISTRY:?set REGISTRY, e.g. harbor.example.com}"
: "${IMAGE_NAMESPACE:?set IMAGE_NAMESPACE, e.g. nexus}"
[ -n "$TAG" ] || { echo "usage: build-push.sh <tag> [--no-push]" >&2; exit 1; }
[ "$TAG" != latest ] || { echo "use a fixed version tag, not latest: update.sh rolls back by tag" >&2; exit 1; }

PREFIX="$REGISTRY/$IMAGE_NAMESPACE"

build() {
  echo "==> building $1"
  docker build "${@:2}" -t "$PREFIX/$1:$TAG"
}

# The Dockerfile paths are written from the repository root (COPY backend/src, COPY uv.lock).
build api -f "$REPO_ROOT/backend/Dockerfile" --target prod "$REPO_ROOT"
build api-migrate -f "$REPO_ROOT/backend/Dockerfile" --target migrate "$REPO_ROOT"
build web -f "$REPO_ROOT/deploy/frontend/Dockerfile" "$REPO_ROOT/frontend"

if [ "$PUSH" = 1 ]; then
  for name in api api-migrate web; do
    echo "==> pushing $name"
    docker push "$PREFIX/$name:$TAG"
  done
fi

echo "done: $PREFIX/{api,api-migrate,web}:$TAG"
