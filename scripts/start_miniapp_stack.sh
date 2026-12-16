#!/usr/bin/env sh
# Один запуск: VPN-bypass + cloudflared + подсказки (нужен sudo один раз).
# CRM API, CRM dialog worker, notification worker и бот запускаются отдельно по README.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

pkill -f 'cloudflared tunnel' 2>/dev/null || true

echo "=== 1/3 Сеть (sudo) ==="
sudo -v
export TUNNEL_PROTOCOL=http2
exec sh scripts/miniapp_tunnel_vpn_bypass.sh