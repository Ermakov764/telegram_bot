#!/usr/bin/env bash
# Full strict acceptance from repo root (telegram_bot_test).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export UFS_INTERNAL_AUTH_KEY="${UFS_INTERNAL_AUTH_KEY:-dev-internal-key}"
export UFS_BASE_URL="${UFS_BASE_URL:-http://127.0.0.1:8090}"
export ACCEPTANCE_STRICT=1
export UFS_DATABASE_URL="${UFS_DATABASE_URL:-postgresql+psycopg://ufs:ufs@127.0.0.1:5433/ufs}"

PY="${PY:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PY" ]]; then
  echo "Create venv: python3 -m venv .venv"
  exit 1
fi

"$PY" -m pip install -q -r scripts/requirements-host-test.txt
"$PY" -m playwright install chromium 2>/dev/null || true
bash scripts/vendor_pdfjs.sh

docker compose -f docker-compose.ufs.yml up -d --build
bash scripts/ufs_db_migrate.sh
for i in $(seq 1 90); do
  if curl -sf -H "X-File-Service-Token: $UFS_INTERNAL_AUTH_KEY" "$UFS_BASE_URL/internal/v1/health/ready" >/dev/null; then
    sleep 2
    break
  fi
  sleep 2
done

"$PY" scripts/test_ufs_unit.py
"$PY" scripts/test_ufs_domain_split.py
"$PY" scripts/test_http_range.py
"$PY" scripts/test_ufs_concurrent_complete.py
UFS_DATABASE_URL="$UFS_DATABASE_URL" UFS_BASE_URL="$UFS_BASE_URL" UFS_INTERNAL_AUTH_KEY="$UFS_INTERNAL_AUTH_KEY" \
  "$PY" scripts/test_ufs_worker_fencing.py
"$PY" scripts/run_acceptance_100.py
"$PY" scripts/run_remediation_r50.py
"$PY" scripts/run_screen_map_parity.py
"$PY" scripts/test_ufs_device_matrix.py
"$PY" scripts/test_ufs_compose_restart.py
UFS_DATABASE_URL="$UFS_DATABASE_URL" "$PY" scripts/ufs_pg_restore_rehearsal.py
"$PY" scripts/test_crm_audit_fixes.py
"$PY" scripts/test_crm_normalized_roundtrip.py
"$PY" scripts/run_crm_r40.py

echo "OK full acceptance"