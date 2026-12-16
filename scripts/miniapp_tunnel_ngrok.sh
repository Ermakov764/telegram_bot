#!/usr/bin/env sh
# HTTPS-туннель для Mini App через ngrok (стабильнее trycloudflare + VPN).
# 1) Токен: https://dashboard.ngrok.com/get-started/your-authtoken
# 2) В .env: NGROK_AUTHTOKEN=...
# 3) sh scripts/miniapp_tunnel_ngrok.sh  (окно не закрывать)
# 4) python -m bot.crm_api_main (при WEBAPP_NGROK_AUTO=1 в .env URL подхватится сам)
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PORT="${WEBAPP_PORT:-8787}"
NGROK="${ROOT}/bin/ngrok"

if [ ! -x "$NGROK" ]; then
  echo "Нет bin/ngrok. Скачайте:" >&2
  echo "  curl -fsSL -o bin/ngrok.tgz https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-amd64.tgz" >&2
  echo "  tar -xzf bin/ngrok.tgz -C bin && chmod +x bin/ngrok" >&2
  exit 1
fi

if [ -f .env ]; then
  # shellcheck disable=SC2046
  export $(grep -E '^NGROK_AUTHTOKEN=' .env | tail -1 | xargs) 2>/dev/null || true
fi

if [ -z "${NGROK_AUTHTOKEN:-}" ]; then
  echo "Добавьте в .env строку NGROK_AUTHTOKEN=… (бесплатный токен с dashboard.ngrok.com)" >&2
  exit 1
fi

mkdir -p data
echo "ngrok → http://127.0.0.1:${PORT} (лог: data/ngrok.log)" >&2
echo "URL: sh scripts/miniapp_ngrok_url.sh" >&2

# Бесплатный ngrok: без заголовка ngrok-skip-browser-warning браузер/Telegram видят interstitial вместо API.
exec "$NGROK" http "$PORT" --log=stdout --log-format=logfmt 2>&1 | tee -a data/ngrok.log