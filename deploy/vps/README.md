# Single-server deployment

This deployment uses Ubuntu 24.04, Docker Compose v2, host nginx and Certbot.
The application directory is `/home/admin/telegram-crm`.
The public Mini App address is `https://app.laborexchange.ru`.

## Runtime

Run commands from the application directory.

```bash
docker compose -f docker-compose.yml -f deploy/vps/compose.yml up -d
docker compose -f docker-compose.yml -f deploy/vps/compose.yml ps
curl --fail https://app.laborexchange.ru/ready
```

The running services are CRM API, CRM dialog worker, notification worker,
Telegram ingress, PostgreSQL and Redis. Only CRM API publishes a host port,
bound to `127.0.0.1:8787`. Host nginx terminates HTTPS. The virtual host blocks
`/internal/`, `/metrics` and `/openapi.json` from public access.

Keep exactly one Telegram polling process per bot token. Stop the previous
installation before starting Telegram ingress on this server. Stop all previous
CRM writers before taking the final migration snapshot. Preserve the old
installation and snapshot until the migration is verified.

The `.env` file is private, mode 600. Production uses `WEBAPP_PRODUCTION=1`,
`WEBAPP_DEV_BYPASS=0`, `FORBID_INSECURE_DEFAULTS=1` and the public HTTPS URL.
Database passwords and internal service credentials are deployment-specific.
Never commit them. The root Compose file supplies the container database URLs.

This VPS timed out connecting to the DNS-resolved Telegram API address
`149.154.166.110` during deployment. Its alternate address `149.154.167.220`
accepted HTTPS with a valid certificate for `api.telegram.org`. The private
environment sets `TELEGRAM_API_IPV4=149.154.167.220`, and the VPS overlay maps
that hostname in the four application containers. This is a temporary routing
workaround. Certificate verification remains enabled. Ask the hosting provider
to investigate connectivity and remove the `extra_hosts` mappings after normal
DNS-based connectivity has been verified. Recheck this mapping if Telegram
connectivity fails or the provider changes its addresses.

## Initial HTTPS installation

The administrator installs `certbot` and `python3-certbot-nginx` using apt.
After the domain resolves to this server, run once with administrator privileges.

```bash
sudo bash deploy/vps/install-nginx.sh
sudo certbot --nginx -d app.laborexchange.ru --redirect
systemctl list-timers certbot.timer
```

Certbot updates the installed virtual host with certificate paths. Preserve its
generated TLS configuration on subsequent application deployments.

## Backups

```bash
bash deploy/vps/backup.sh
```

Backups are stored under `/home/admin/crm-backups`, with a custom-format PostgreSQL
dump, the `/app/data` archive, private environment and configuration files.
The script validates archive readability, publishes completed backups atomically,
and retains completed directories for fourteen days. `flock` prevents overlapping
runs. A cron entry under `admin` runs it every six hours.

```cron
17 */6 * * * /bin/bash /home/admin/telegram-crm/deploy/vps/backup.sh >> /home/admin/crm-backups/backup.log 2>&1
```

Test a PostgreSQL restore in a separate database with `pg_restore --exit-on-error`
and compare entity counts. A successful archive listing alone does not establish
recoverability. PostgreSQL dumps provide a consistent database snapshot. Files
are archived subsequently, so the two snapshots are not an atomic unit.

Local scheduled copies reside on the same VPS. The encrypted off-site schedule
below copies completed snapshots to Yandex Object Storage. The operator also
keeps the encryption recovery configuration on a separate workstation.

## File storage and capacity

External S3 uses `deploy/vps/compose-s3.yml` as the third Compose file. Set
`COMPOSE_FILE=docker-compose.yml:deploy/vps/compose.yml:deploy/vps/compose-s3.yml`
in the server `.env` after provisioning. The overlay starts the file API, worker,
metadata PostgreSQL and ClamAV. S3Mock remains behind the disabled `ufs` profile.

Provision `UFS_POSTGRES_PASSWORD` and `UFS_INTERNAL_AUTH_KEY` in `.env`, and a
mode-600 `secrets/ufs.env` with the file service database URL, internal key,
S3 endpoint, region, access key, secret key and three bucket settings. The
quarantine, originals and derivatives settings can share one private bucket
because their object key prefixes differ. For Selectel use
`UFS_S3_ADDRESSING_STYLE=virtual` and `UFS_S3_CREATE_BUCKETS=false`.
Set `UFS_CLAMAV_HOST=ufs-clamav`, `UFS_READY_REQUIRES_CLAMAV=true`,
`UFS_FORBID_INSECURE_DEFAULTS=true` and `UFS_HEAVY_WORKERS=1`.

Verify file-service readiness and a complete upload/download before setting
`UFS_ENABLED=1` in CRM. Legacy Telegram documents remain readable and previewable.
The archive worker backfills existing Telegram attachments and processes new
committed references. Check its pending and retry counts before declaring the
migration complete.

Backups include the file metadata database and private UFS configuration when
`secrets/ufs.env` exists. Document objects reside in S3 and require a separate
backup destination and retention policy. Bucket versioning preserves prior
versions, including temporary upload objects, and these consume storage.

All production services restart automatically with Docker. Container logs rotate at
10 MB with three files each. This is a single-server installation with downtime
during a server failure. Load capacity and automatic failover are not established
by the deployment smoke tests.

## Telegram document archive

`telegram-file-archive` discovers historical attachments and processes a durable
`crm_telegram_file_archive` queue. New file references are queued in the same SQL
transaction as their CRM record. Downloads, antivirus checks, S3 writes and byte
comparison run outside business transactions. Expiring leases and fencing allow
multiple archive workers. Failed transfers remain pending with capped backoff.
The superuser system health response includes pending and retry counts.
Verified archived documents are read from UFS through their existing Telegram
identifier, preserving business references and authorization checks.

## Encrypted off-site backup

`offsite-backup.sh` requires a separately provisioned `secrets/rclone.conf` with
mode 600. Configure an S3 source and a `primary` alias pointing at the main bucket,
a second provider's S3 remote, and a `backup` crypt remote pointing to a private
prefix in the second bucket. Enable standard filename encryption and directory
name encryption. Generate independent random crypt passwords. Keep the complete
configuration in a separate offline recovery location. Its loss makes encrypted
backups unrecoverable.

The script takes database snapshots, copies document objects, preserves replaced
objects under `previous/<timestamp>`, uploads encrypted database snapshots, then
verifies those snapshots with `cryptcheck`. Quarantine and preview staging objects
are excluded. Source deletions do not delete remote copies. Retention on the
backup provider must be configured separately after choosing recovery requirements.

Before scheduling, run the script manually, restore a database snapshot and a
sample document from the crypt remote, and compare the restored bytes. For a full
object verification use `rclone cryptcheck primary: backup:documents --one-way`
with the same exclusions. Schedule only after the remote credentials, encryption
recovery configuration and restoration have been verified. This is separate from
bucket versioning and from the local six-hour snapshot schedule.


### Deployed off-site configuration

The private Yandex bucket `s3-storage-laborexchange-reserve` stores the encrypted
`crm-encrypted` prefix. Versioning is enabled. The admin crontab runs
`offsite-backup.sh` every six hours at minute 37, alongside the local snapshot
schedule at minute 17. Logs are in `~/crm-backups/offsite-backup.log`; the latest
successful snapshot identifier is in `~/crm-backups/offsite-last-success`.
Treat an identifier older than seven hours as a missed backup requiring investigation.

The first remote snapshot `20261221T122521Z` was downloaded, decrypted and checked
against SHA256SUMS. Both databases were restored into temporary PostgreSQL
databases and removed after checking counts. All 822 copied document objects
passed cryptcheck; three originals were restored and compared byte-for-byte.

Encryption recovery configuration is stored with mode 600 on the operator's
workstation at `~/.local/state/telegram-crm/recovery/rclone.conf`. Keep a further
copy in an offline recovery location or password manager.

After a successful off-site run, `backup-retention.py --apply` retains every
database snapshot for seven days, one per day through thirty days and one per
calendar month for six calendar months. The newest verified snapshot is retained.
Pruning requires a fresh success marker and a manifest present at the destination.
Document history and provider-side noncurrent object versions are retained
separately and can continue to consume space.

`monitor.py` runs every minute on both hosts. Its private `secrets/monitor.json`
contains Telegram delivery credentials and recipient 648467402. It checks
container health, HTTP readiness, disk usage, snapshot age and antivirus signature
age. Three consecutive failing checks trigger an alert, with reminders every six
hours and a recovery notification. The standby also checks the public primary
URL. Delivery depends on Telegram API connectivity from the monitoring host.

## Standby recovery server

The recovery server is `168.113.186.159` with Ubuntu 24.04, two CPU cores,
4 GB RAM and a 60 GB disk. SSH key access is configured for `admin`, with Docker
membership and passwordless sudo. Its project directory is
`/home/admin/telegram-crm`. Both servers are in the IXcellerate Moscow facility.

Append `deploy/vps/compose-standby.yml` to `COMPOSE_FILE` on this server. It puts
Telegram ingress, dialog processing, notifications, document archival and the
file worker behind the `active` profile. The API binds to loopback. Keep the
recovery API accessible through SSH until a promotion is planned.

The initial restoration uses snapshot `20261222T213701Z`, downloaded and
decrypted from Yandex into `/home/admin/crm-restore/20261222T213701Z` and verified
against its SHA256SUMS. The CRM database contains 26 applications, 11 orders and
150 ready archive references. The file database contains 152 files and versions.
The restored databases are a point-in-time copy. Continuous replication and
automatic promotion require separate configuration.

`sync-standby.py` checks the encrypted `latest-verified` marker every ten minutes.
It checks snapshot hashes and the CRM image digest, restores both databases into
staging databases and application data into a new volume, then replaces the
inactive standby data and verifies readiness. Existing background writers and a
`~/crm-restore/promoted` marker prevent refresh. Handled promotion failures restore
the previous databases and environment. A host failure during database replacement
requires inspection of the `_previous` databases before restarting refresh.
Completed snapshots are produced every six hours, which defines the recovery
point window. Old restore directories and application volumes require capacity
review. Automatic primary fencing, DNS switching and standby HTTPS remain pending
provider API configuration and a controlled switching test.

All 822 document objects were decrypted into `/home/admin/crm-restore/documents`
and verified against the encrypted remote using `rclone cryptcheck`. Application
data was extracted into the local Docker volume. The CRM image digest matches
the digest recorded in the snapshot.

During recovery, the ClamAV CDN rejected database downloads. The existing
signature databases from the primary were copied into the standby ClamAV volume
to allow startup. Those signatures are dated December 14, 2026. Resolve update
access and verify fresh signatures before using the standby for production uploads.

Before promotion, fence the previous primary and take a final snapshot when it
is reachable. Refresh both databases and application data from the chosen
snapshot, verify document availability, configure HTTPS and routing, and then
enable the `active` profile. The production S3 configuration contains credentials
with write access. Keep recovery tests limited to reads. Starting workers on an
old snapshot can resend notifications and repeat queued operations.

The standby uses the deployed application images copied from the primary.
Keep the corresponding source commit and image versions with future recovery
snapshots so that an unavailable primary does not prevent rebuilding them.
