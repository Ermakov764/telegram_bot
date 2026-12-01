#!/usr/bin/env sh
# Проксирует локальный Mini App API наружу по HTTPS (для Telegram WebApp).
# Скопируйте выданный URL в .env → WEBAPP_PUBLIC_URL (без слэша в конце).
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ "${TUNNEL_VPN_BYPASS:-}" = "1" ] && [ -z "${TUNNEL_VPN_BYPASS_DONE:-}" ]; then
  exec sh "${SCRIPT_DIR}/miniapp_tunnel_vpn_bypass.sh"
fi
PORT="${WEBAPP_PORT:-8787}"
# При блокировке UDP/QUIC: TUNNEL_PROTOCOL=http2 sh scripts/miniapp_tunnel.sh
PROTO="${TUNNEL_PROTOCOL:-quic}"
PROJECT_BIN="${SCRIPT_DIR}/../bin/cloudflared"
CF=""
for c in cloudflared "${PROJECT_BIN}" "${HOME}/.local/bin/cloudflared"; do
  if [ -n "$c" ] && [ -x "$c" ] 2>/dev/null; then
    CF="$c"
    break
  fi
  if command -v "$c" >/dev/null 2>&1; then
    CF="$(command -v "$c")"
    break
  fi
done
if [ -n "$CF" ]; then
  LOG="${SCRIPT_DIR}/../data/last_tunnel.log"
  mkdir -p "${SCRIPT_DIR}/../data"
  echo "Лог туннеля (URL): $LOG" >&2
  if [ "$PROTO" = "http2" ]; then
    "$CF" tunnel --url "http://127.0.0.1:${PORT}" --protocol http2 2>&1 | tee -a "$LOG"
  else
    "$CF" tunnel --url "http://127.0.0.1:${PORT}" 2>&1 | tee -a "$LOG"
  fi
  exit $?
fi
echo "cloudflared не найден. Скачайте в проект:" >&2
echo "  mkdir -p bin && curl -fsSL -o bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64" >&2
echo "  chmod +x bin/cloudflared && ./bin/cloudflared tunnel --url http://127.0.0.1:${PORT}" >&2
echo "Или: sudo dpkg -i cloudflared-linux-amd64.deb (официальный .deb с GitHub)" >&2
echo "Или: ngrok http ${PORT}" >&2
exit 1