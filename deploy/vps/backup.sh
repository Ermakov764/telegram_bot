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

"${compose[@]}" exec -T crm-postgres pg_dump -U crm -d crm -Fc > "$temporary/crm.dump"
"${compose[@]}" exec -T crm-postgres pg_restore --list < "$temporary/crm.dump" > /dev/null
"${compose[@]}" exec -T crm-api tar -C /app/data -czf - . > "$temporary/app-data.tar.gz"
tar -tzf "$temporary/app-data.tar.gz" > /dev/null
cp .env "$temporary/environment.env"
cp docker-compose.yml "$temporary/docker-compose.yml"
cp deploy/vps/compose.yml "$temporary/compose-vps.yml"
if [[ -f secrets/ufs.env ]]; then
  "${compose[@]}" exec -T ufs-postgres pg_dump -U ufs -d ufs -Fc > "$temporary/ufs.dump"
  "${compose[@]}" exec -T ufs-postgres pg_restore --list < "$temporary/ufs.dump" > /dev/null
  cp deploy/vps/compose-s3.yml "$temporary/compose-s3.yml"
  cp secrets/ufs.env "$temporary/ufs.env"
fi
docker image inspect telegram-crm:local --format '{{.Id}}' > "$temporary/image-id.txt"
(cd "$temporary" && sha256sum -- * > SHA256SUMS)
mv "$temporary" "$backup_root/$stamp"
trap - EXIT
echo "Backup created at $backup_root/$stamp"

# Only completed backups older than fourteen days are eligible for removal.
find "$backup_root" -mindepth 1 -maxdepth 1 -type d -name '????????T??????Z' -mtime +14 -exec rm -rf -- {} +
