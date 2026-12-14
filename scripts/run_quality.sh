#!/usr/bin/env bash
# Единая локальная проверка: синтаксис, линтер, контрактные тесты, покрытие.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -x "$ROOT/.venv/bin/python" ]]; then
  PY="$ROOT/.venv/bin/python"
else
  PY="${PYTHON:-python3}"
fi

"$PY" -m compileall -q bot services/file_service/app
"$PY" -m ruff check bot services/file_service/app tests
"$PY" -m pytest \
  --cov=bot \
  --cov=services/file_service/app \
  --cov-report=term-missing \
  tests
