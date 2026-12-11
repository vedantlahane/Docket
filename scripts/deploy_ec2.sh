#!/usr/bin/env bash
# Idempotent EC2 deploy with automatic rollback to previous Git commit/image if /readyz smoke fails.
set -euo pipefail

ENV_FILE="${1:-.env.prod}"
PREV_SHA="$(git rev-parse HEAD)"

echo "Deploying commit $(git rev-parse --short HEAD) with ${ENV_FILE}..."
docker compose --env-file "${ENV_FILE}" up -d --build

if ! ./scripts/smoke_test.sh "http://127.0.0.1"; then
  echo "ERROR: Post-deploy smoke test failed! Rolling back to ${PREV_SHA}..." >&2
  git checkout "${PREV_SHA}"
  docker compose --env-file "${ENV_FILE}" up -d --build
  ./scripts/smoke_test.sh "http://127.0.0.1"
  exit 1
fi

echo "Deployment verified healthy."
