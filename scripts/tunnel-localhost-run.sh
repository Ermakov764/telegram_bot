#!/usr/bin/env bash
# HTTPS через SSH на localhost.run (нужен openssh-client).
set -euo pipefail
PORT="${1:-8787}"
echo "Сначала запустите CRM API: python -m bot.crm_api_main"
echo "В выводе ищите строку с https://… — её в WEBAPP_PUBLIC_URL"
exec ssh -o StrictHostKeyChecking=accept-new -R 80:127.0.0.1:"$PORT" nokey@localhost.run