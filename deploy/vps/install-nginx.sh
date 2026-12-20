#!/usr/bin/env bash
set -euo pipefail

if [[ $(id -u) != 0 ]]; then
    echo 'Run with sudo to install the nginx virtual host.' >&2
    exit 1
fi

source_dir=$(cd -- "$(dirname -- "$0")" && pwd)
target=/etc/nginx/conf.d/telegram-crm.conf
if [[ -e "$target" ]]; then
    echo 'The virtual host already exists. Review it before changing it.' >&2
    exit 1
fi

install -m 644 "$source_dir/app.nginx.conf" "$target"
if ! nginx -t; then
    rm -- "$target"
    exit 1
fi
systemctl reload nginx
echo 'HTTP virtual host installed. Next run certbot --nginx -d app.laborexchange.ru --redirect.'
