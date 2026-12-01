#!/usr/bin/env sh
# Показать публичный HTTPS URL запущенного ngrok (нужен ngrok на :4040).
set -e
URL="$(curl -sS -m 3 http://127.0.0.1:4040/api/tunnels 2>/dev/null | python3 -c "
import json,sys
try:
    d=json.load(sys.stdin)
    for t in d.get('tunnels') or []:
        u=t.get('public_url') or ''
        if u.startswith('https://'):
            print(u.rstrip('/'))
            break
except Exception:
    pass
" 2>/dev/null)"
if [ -z "$URL" ]; then
  echo "ngrok не запущен или API :4040 недоступен. Запустите: sh scripts/miniapp_tunnel_ngrok.sh" >&2
  exit 1
fi
echo "$URL"