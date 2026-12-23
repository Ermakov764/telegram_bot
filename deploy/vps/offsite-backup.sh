#!/usr/bin/env bash
set -euo pipefail
umask 077

project_dir=$(cd -- "$(dirname -- "$0")/../.." && pwd)
backup_root=${CRM_BACKUP_DIR:-"$HOME/crm-backups"}
config="$project_dir/secrets/rclone.conf"
image='rclone/rclone@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134'
[[ -f "$config" ]] || { echo 'Missing secrets/rclone.conf' >&2; exit 1; }
mkdir -p "$backup_root"
exec 8>"$backup_root/.offsite.lock"
flock -n 8 || exit 0

CRM_BACKUP_WAIT=1 bash "$project_dir/deploy/vps/backup.sh"
latest=$(python3 - "$backup_root" <<'PY'
import re,sys
from pathlib import Path
paths = sorted(p.name for p in Path(sys.argv[1]).iterdir()
               if p.is_dir() and re.fullmatch(r'\d{8}T\d{6}Z', p.name) and (p / 'SHA256SUMS').is_file())
if not paths:
    raise SystemExit('No completed database backup')
print(paths[-1])
PY
)
(cd "$backup_root/$latest" && sha256sum --quiet -c SHA256SUMS)
run=(docker run --rm -i --user "$(id -u):$(id -g)"
  -v "$config:/config/rclone/rclone.conf:ro"
  -v "$backup_root:/backups:ro"
  "$image" --config /config/rclone/rclone.conf
  --log-level ERROR --stats 0 --transfers 2 --checkers 4)

# primary points to the main bucket through an alias; backup is an encrypted remote.
# Retain copies of replaced objects and retain objects removed from the source.
"${run[@]}" copy primary: backup:documents \
  --exclude '/quarantine/**' --exclude '/staging/**' \
  --backup-dir "backup:previous/$latest"
"${run[@]}" copy "/backups/$latest" "backup:database/$latest" --immutable
"${run[@]}" cryptcheck "/backups/$latest" "backup:database/$latest" --one-way
printf '%s\n' "$latest" | "${run[@]}" rcat backup:latest-verified
printf '%s\n' "$latest" > "$backup_root/.offsite-last-success.tmp"
mv "$backup_root/.offsite-last-success.tmp" "$backup_root/offsite-last-success"
echo "Encrypted off-site backup verified: $latest"
python3 "$project_dir/deploy/vps/backup-retention.py" --apply
