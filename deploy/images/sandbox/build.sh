#!/bin/sh
# Build the Nexus sandbox base image. The context is the repository root, because the
# image installs the session engine from server/agent/.
set -eu

cd "$(dirname "$0")/../../.."

tag="${1:-nexus-sandbox-base:latest}"

docker build --file deploy/images/sandbox/Dockerfile --tag "$tag" .
