#!/usr/bin/env sh
# Быстрая проверка Mini App + туннеля (запускать из telegram_bot_test).
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PORT="${WEBAPP_PORT:-8787}"
LOG="$ROOT/data/last_tunnel.log"

echo "=== Процессы ==="
pgrep -af 'cloudflared tunnel' || echo "  cloudflared: НЕ ЗАПУЩЕН (будет Error 1033)"
pgrep -af 'python -m bot' || echo "  bot: не найден"

echo ""
echo "=== Локальный API :$PORT ==="
if curl -sS -m 3 "http://127.0.0.1:${PORT}/api/health" 2>/dev/null; then
  echo ""
else
  echo "  не отвечает — запустите: python -m bot.crm_api_main"
fi

echo ""
echo "=== Маршрут к Cloudflare edge ==="
ip route get 198.41.200.63 2>/dev/null | head -1 || true

echo ""
echo "=== URL туннеля ==="
URL=""
if [ -f "$LOG" ]; then
  URL="$(grep -oE 'https://[a-z0-9]+(-[a-z0-9]+)+\.trycloudflare\.com' "$LOG" | tail -1)"
fi
if [ -z "$URL" ] && [ -f .env ]; then
  URL="$(grep '^WEBAPP_PUBLIC_URL=' .env | cut -d= -f2- | tr -d '"')"
fi
if [ -z "$URL" ]; then
  echo "  не найден (запустите tunnel, см. data/last_tunnel.log)"
  exit 0
fi
echo "  $URL"

HA=0
if pgrep -f 'cloudflared tunnel' >/dev/null 2>&1; then
  METRICS="$(curl -sS -m 2 http://127.0.0.1:20241/metrics 2>/dev/null || true)"
  HA="$(printf '%s' "$METRICS" | awk '/^cloudflared_tunnel_ha_connections / {print $2; exit}')"
  [ -z "$HA" ] && HA=0
  echo ""
  echo "=== cloudflared (локальные метрики) ==="
  printf '%s' "$METRICS" | awk '/^cloudflared_tunnel_ha_connections |^cloudflared_tunnel_user_hostnames/{print "  " $0}' | head -3
fi

echo ""
echo "=== Публичный /api/health ==="
BODY="$(curl -sS -m 15 "${URL}/api/health" 2>&1)" || BODY="curl failed"
case $BODY in
  '{"ok":"1"'}*|*'"ok":"1"'*)
    echo "  OK: $BODY"
    ;;
  *)
    if printf '%s' "$BODY" | grep -q '1033'; then
      if [ "$HA" = "1" ] || [ "$HA" = "1.0" ]; then
        echo "  Error 1033 снаружи, но коннектор локально активен (ha_connections=1)."
        echo "  Часто из-за VPN: edge не шлёт трафик на quick tunnel. Проверьте Mini App в Telegram"
        echo "  (телефон) или ngrok/VPS. curl с ПК может врать."
      else
        echo "  Error 1033 — cloudflared не держит этот URL (терминал закрыт или старый URL)."
        echo "  Заново: pkill -f cloudflared; TUNNEL_PROTOCOL=http2 sh scripts/miniapp_tunnel_vpn_bypass.sh"
      fi
    elif printf '%s' "$BODY" | grep -q '502'; then
      echo "  502 — туннель есть, но бот/API на 127.0.0.1:$PORT не отвечает."
    else
      echo "  ответ не JSON (первые 120 символов):"
      printf '%s\n' "$BODY" | head -c 120
      echo ""
    fi
    ;;
esac