#!/usr/bin/env bash
# HTTPS-туннель на :8787 через localtunnel (нужен node/npx).
set -euo pipefail
PORT="${1:-8787}"
echo "Сначала запустите CRM API: python -m bot.crm_api_main"
echo "Ждём URL (скопируйте https://… в WEBAPP_PUBLIC_URL)…"
exec npx --yes localtunnel --port "$PORT"