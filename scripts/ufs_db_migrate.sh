#!/usr/bin/env bash
# Apply UFS Alembic migrations to the compose Postgres (existing volumes need this once).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FS="$ROOT/services/file_service"
export UFS_DATABASE_URL="${UFS_DATABASE_URL:-postgresql+psycopg://ufs:ufs@127.0.0.1:5433/ufs}"
export PYTHONPATH="$FS"
PY="${PY:-$ROOT/.venv/bin/python}"
cd "$FS"
"$PY" -c "from app.db import init_db; init_db()"
echo "OK ufs db migrate"