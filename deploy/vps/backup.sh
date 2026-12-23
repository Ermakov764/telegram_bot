#!/usr/bin/env bash
set -euo pipefail
umask 077

project_dir=$(cd -- "$(dirname -- "$0")/../.." && pwd)
backup_root=${CRM_BACKUP_DIR:-"$HOME/crm-backups"}
mkdir -p "$backup_root"
exec 9>"$backup_root/.backup.lock"
if [[ "${CRM_BACKUP_WAIT:-0}" == "1" ]]; then
  flock -w 300 9
else
  flock -n 9 || exit 0
fi

cd "$project_dir"
compose=(docker compose -f docker-compose.yml -f deploy/vps/compose.yml)
if [[ -f secrets/ufs.env ]]; then
  compose+=(-f deploy/vps/compose-s3.yml)
fi
stamp=$(date -u +%Y%m%dT%H%M%SZ)
temporary=$(mktemp -d "$backup_root/.pending.XXXXXXXX")
trap 'rm -rf -- "$temporary"' EXIT
python3 - "$temporary" <<'PY'
import json,sys
from pathlib import Path
sys.path.insert(0, 'deploy/vps')
from backup_images import running_images
Path(sys.argv[1], 'running-images.json').write_text(json.dumps(running_images()))
PY

"${compose[@]}" exec -T crm-postgres pg_dump -U crm -d crm -Fc > "$temporary/crm.dump"
"${compose[@]}" exec -T crm-postgres pg_restore --list < "$temporary/crm.dump" > /dev/null
api_container=$("${compose[@]}" ps -aq crm-api)
[[ -n "$api_container" ]] || { echo 'CRM API container is missing' >&2; exit 1; }
# Docker can export the mounted data of a stopped API during a quiesced backup.
docker cp "$api_container:/app/data/." - | gzip > "$temporary/app-data.tar.gz"
tar -tzf "$temporary/app-data.tar.gz" > /dev/null
cp .env "$temporary/environment.env"
cp docker-compose.yml "$temporary/docker-compose.yml"
cp deploy/vps/compose.yml "$temporary/compose-vps.yml"
if [[ -f secrets/ufs.env ]]; then
  "${compose[@]}" exec -T ufs-postgres pg_dump -U ufs -d ufs -Fc > "$temporary/ufs.dump"
  "${compose[@]}" exec -T ufs-postgres pg_restore --list < "$temporary/ufs.dump" > /dev/null
  cp deploy/vps/compose-s3.yml "$temporary/compose-s3.yml"
  if [[ -f deploy/vps/freshclam.conf ]]; then
    cp deploy/vps/freshclam.conf "$temporary/freshclam.conf"
  fi
  cp secrets/ufs.env "$temporary/ufs.env"
fi
python3 - "$temporary" <<'PY'
import json,sys
from pathlib import Path
sys.path.insert(0, 'deploy/vps')
from backup_images import running_images
snapshot = Path(sys.argv[1])
records = json.loads((snapshot / 'running-images.json').read_text())
if records != running_images():
    raise SystemExit('Application changed during backup; retry after deployment')
(snapshot / 'image-id.txt').write_text(records[0]['id'] + '\n')
PY
python3 deploy/vps/backup_images.py "$backup_root" "$temporary"
(cd "$temporary" && sha256sum -- * > SHA256SUMS)
mv "$temporary" "$backup_root/$stamp"
trap - EXIT
echo "Backup created at $backup_root/$stamp"

# Only completed backups older than fourteen days are eligible for removal.
find "$backup_root" -mindepth 1 -maxdepth 1 -type d -name '????????T??????Z' -mtime +14 -exec rm -rf -- {} +
python3 deploy/vps/backup_cleanup.py "$backup_root"
