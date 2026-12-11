#!/usr/bin/env bash
# Post-deploy smoke verification for EC2 / Nginx stack.
set -euo pipefail

BASE_URL="${1:-http://127.0.0.1}"

echo "[1/4] Checking /api/v1/healthz..."
curl -fsS "${BASE_URL}/api/v1/healthz" >/dev/null

echo "[2/4] Checking /api/v1/readyz..."
curl -fsS "${BASE_URL}/api/v1/readyz" >/dev/null

echo "[3/4] Verifying internal /api/v1/metrics and /docs are blocked publicly (404)..."
metrics_code="$(curl -s -o /dev/null -w '%{http_code}' "${BASE_URL}/api/v1/metrics")"
docs_code="$(curl -s -o /dev/null -w '%{http_code}' "${BASE_URL}/docs")"
test "${metrics_code}" = "404"
test "${docs_code}" = "404"

echo "[4/4] Verifying SPA root serves HTTP 200..."
root_code="$(curl -s -o /dev/null -w '%{http_code}' "${BASE_URL}/")"
test "${root_code}" = "200"

echo "Smoke test PASSED cleanly against ${BASE_URL}"
