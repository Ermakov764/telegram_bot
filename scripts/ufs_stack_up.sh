#!/usr/bin/env bash
# Start UFS dev stack from repo root (works with Cyrillic paths).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export UFS_INTERNAL_AUTH_KEY="${UFS_INTERNAL_AUTH_KEY:-dev-internal-key}"
echo "Working directory: $ROOT"
if ! python3 -c "import httpx" 2>/dev/null; then
  echo "Installing httpx for acceptance tests..."
  python3 -m pip install --user "httpx>=0.27,<1" || python3 -m pip install "httpx>=0.27,<1"
fi
docker compose -f docker-compose.ufs.yml up -d --build
echo "Wait for API..."
for i in $(seq 1 60); do
  if curl -sf -H "X-File-Service-Token: $UFS_INTERNAL_AUTH_KEY" \
    "http://127.0.0.1:8090/internal/v1/health/ready" >/dev/null 2>&1; then
    echo "UFS ready."
    exit 0
  fi
  sleep 3
done
echo "UFS not ready after 180s — check: docker compose -f docker-compose.ufs.yml logs file-service"
exit 1