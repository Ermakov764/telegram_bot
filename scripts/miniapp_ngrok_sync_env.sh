#!/usr/bin/env sh
# Записать текущий ngrok HTTPS URL в .env (если всё же нужен файл на диске).
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
URL="$(sh scripts/miniapp_ngrok_url.sh)"
ENV="${ROOT}/.env"
if [ ! -f "$ENV" ]; then
  echo "$URL" >"${ENV}.new"
  echo "Создайте .env из .env.example, затем повторите" >&2
  exit 1
fi
if grep -q '^WEBAPP_PUBLIC_URL=' "$ENV"; then
  sed -i "s|^WEBAPP_PUBLIC_URL=.*|WEBAPP_PUBLIC_URL=${URL}|" "$ENV"
else
  printf '\nWEBAPP_PUBLIC_URL=%s\n' "$URL" >>"$ENV"
fi
echo "Обновлено: WEBAPP_PUBLIC_URL=$URL"