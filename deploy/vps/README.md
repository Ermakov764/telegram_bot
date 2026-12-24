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

The script takes database snapshots, archives the exact running CRM, file-service and
Telegram transport images by digest, copies document objects, preserves replaced
objects under `previous/<timestamp>`, uploads encrypted database snapshots, then
verifies images, documents and snapshots with `cryptcheck`. The verified marker is
published last. Image archives are stored once per digest in the encrypted `images/`
prefix and their checksums are recorded in each snapshot’s `images.json`. Quarantine and preview staging objects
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
`timeout --kill-after=120s 45m bash deploy/vps/offsite-backup.sh --scheduled`
every ten minutes. The script creates a snapshot when the latest verified copy is
six hours old, or retries a failed run. A file lock excludes overlapping runs.
The separate local snapshot cron is removed to avoid duplicate snapshots. Logs are in `~/crm-backups/offsite-backup.log`; the latest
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
age and local HTTPS certificate expiry within fourteen days. Three consecutive failing checks trigger an alert, with reminders every six
hours and a recovery notification. The standby also checks the public primary
URL. Delivery depends on Telegram API connectivity from the monitoring host.

## Standby recovery server

The recovery server is `168.113.186.159` with Ubuntu 24.04, two CPU cores,
4 GB RAM and a 60 GB disk. SSH key access is configured for `admin`, with Docker
membership and passwordless sudo. Its project directory is
`/home/admin/telegram-crm`. Both servers are in the IXcellerate Moscow facility.

Append `deploy/vps/compose-standby.yml` to `COMPOSE_FILE` on this server. It puts
Telegram ingress, dialog processing, notifications, document archival and the
file worker behind the `active` profile. The API binds to loopback. Standby Nginx serves only GET `/ready` publicly and
returns 503 for other requests. The production Nginx configuration is saved at
`/etc/nginx/telegram-crm.pre-test.conf` for manual promotion.

The initial restoration uses snapshot `20261222T213701Z`, downloaded and
decrypted from Yandex into `/home/admin/crm-restore/20261222T213701Z` and verified
against its SHA256SUMS. The CRM database contains 26 applications, 11 orders and
150 ready archive references. The file database contains 152 files and versions.
The restored databases are a point-in-time copy. Continuous replication and
automatic promotion require separate configuration.

`sync-standby.py` checks the encrypted `latest-verified` marker every ten minutes.
It checks snapshot hashes, downloads missing application images from the encrypted
backup and checks archive hashes and imported Docker digests before changing services.
It restores both databases into
staging databases and application data into a new volume, then replaces the
inactive standby data and verifies readiness. Existing background writers and a
`~/crm-restore/promoted` marker prevent refresh. Handled promotion failures restore
the previous databases, image tags and environment. A persistent
`~/crm-restore/restore-in-progress` journal blocks another refresh after a host failure
during replacement. Inspect the current and `_previous` databases and restore the
matching environment and image tags before removing this journal. Failed backups
and refreshes produce dedicated failure markers monitored on the next checks.
Completed snapshots are produced every six hours, which defines the recovery
point window. The owner selected manual switching on December 23, 2026.
Changes after the last completed snapshot can be lost during emergency recovery.
Local restore directories are kept for fourteen days and the two newest recovery
volumes are retained. Docker also protects any volume still referenced by a container.
Local image archives are removed when no local snapshot references them. Remote image
archives are retained to support older snapshots and require capacity review. Changes to file-service
credentials still require explicitly synchronizing the standby configuration before restore.
HTTPS and provider power/DNS operations passed the controlled test below.

All 822 document objects were decrypted into `/home/admin/crm-restore/documents`
and verified against the encrypted remote using `rclone cryptcheck`. Application
data was extracted into the local Docker volume. The CRM image digest matches
the digest recorded in the snapshot.

The official ClamAV CDN returned HTTP 403 from these hosts. `freshclam.conf`
uses the community mirror `https://clamav-mirror.ru` over HTTPS. FreshClam
verifies the signed CVD files and load-tests downloaded databases. A staged
update to daily version 28219, built December 22, 2026, passed both its database
test and `sigtool --info` signature verification. Monitoring alerts when the
daily database becomes older than three days. Concurrent database reloading is
disabled to reduce peak RAM use on the 4 GB standby. Scans wait during reload.
The mirror is independently operated. Its availability is an external dependency.

Before promotion, fence the previous primary and take a final snapshot when it
is reachable. Refresh both databases and application data from the chosen
snapshot, verify document availability, configure HTTPS and routing, and then
enable the `active` profile. The production S3 configuration contains credentials
with write access. Keep recovery tests limited to reads. Starting workers on an
old snapshot can resend notifications and repeat queued operations.

The standby uses the deployed application images copied from the primary.
Keep the corresponding source commit and image versions with future recovery
snapshots so that an unavailable primary does not prevent rebuilding them.


## Controlled switching test, December 23, 2026

All times below are Moscow time. Application writers were stopped before the
verified snapshot `20261223T000850Z` was created at 03:08:50. Both databases and
application data were restored to standby and passed readiness checks.

- 03:09:46 — FirstVDS accepted the primary stop request.
- 03:10:07 — FirstVDS reported the server shut down, with start enabled and stop disabled.
- 03:10:24 — Selectel A record changed to `168.113.186.159`, TTL 60.
- An external request through public DNS returned HTTP 200 from the standby IP.
- 03:11:55 — FirstVDS accepted the primary start request.
- 03:12:51 — Primary HTTPS passed and DNS returned to `168.113.184.139`.
- All eleven primary services resumed. The temporary recovery timer was removed.

The test covered provider fencing, snapshot restoration, TLS, DNS routing and
return to the primary. Standby writers remained stopped and its public routes
were limited to readiness. Production writes on a promoted standby and reverse
data migration were outside this test. Automatic failover is disabled.

## Manual recovery procedure

Run commands on the standby from `/home/admin/telegram-crm`. Provider credentials
are stored in `secrets/failover-access.json`, readable only by the owner.
`provider-access.py status` displays DNS and provider state without credentials.

1. Inspect alerts, public readiness and `provider-access.py status`. Confirm the
   recovery decision and the timestamp in `~/crm-restore/restored-snapshot`.
   When the primary is reachable, stop all application writers and API, then run
   `bash deploy/vps/offsite-backup.sh` there to capture a final consistent copy.
2. Run `python3 deploy/vps/provider-access.py stop-primary`. Poll `status` until
   FirstVDS reports `show_start=on` and `show_stop=off`. Resolve an uncertain
   provider state before activating standby writers.
3. Run `python3 deploy/vps/sync-standby.py` for a fresh verified copy. The script
   rejects copies older than seven hours. Recovery from an older snapshot needs
   explicit operator selection and review of the lost-change window.
4. Hold `~/crm-restore/.standby.lock` using `flock`, create
   `~/crm-restore/promoted`, and recheck the selected snapshot. The marker blocks
   scheduled restoration. Keep it present throughout production operation.
5. Restore the production Nginx configuration from
   `/etc/nginx/telegram-crm.pre-test.conf`, run `sudo nginx -t`, and reload Nginx.
   Check certificate validity and document reads. Start workers with
   `docker compose --profile active up -d --no-build`. Verify every container,
   API readiness and Telegram connectivity.
6. Run `python3 deploy/vps/provider-access.py dns-standby`, then verify public
   HTTPS, sign-in and a complete application workflow. Resolvers with cached
   records can continue using the previous address until their cache expires.
7. On the active standby, enable the six-hour local/off-site backup cron jobs
   from the primary and update monitoring to include every active worker and
   `~/crm-backups/offsite-last-success`. Verify a new off-site backup immediately.
8. Returning service to the original primary requires stopping standby writers,
   a new verified snapshot, restoration to the original primary and checks
   before switching DNS back. Keep the old primary off until this is arranged.

The standby certificate was copied from the primary during setup. Certificate
renewal and transfer to an inactive standby require operator maintenance. Verify
its expiry before recovery and renew/copy it before expiry.


## Read-only load check

The standby was tested through loopback against `/ready` and `/api/webapp-config`.
Across 860 requests there were zero HTTP failures. At concurrency 1, 10, 25 and
50, p95 latency was approximately 75 ms, 940 ms, 2.34 s and 4.59 s. Throughput
remained around 22 requests per second. These measurements cover readiness and
configuration reads. Authenticated order creation, file uploads and Telegram
traffic require a separate representative workload before a capacity claim.


## Verification after deployment

The full `tests` suite passed with both PostgreSQL test URLs pointing to a
separate disposable PostgreSQL 16 container through an SSH tunnel. The container
and tunnel were removed afterward. Certificate-expiry monitoring also passed its
regression test. The test runner emitted one existing Starlette/httpx deprecation
warning.

Both scanners accepted a clean in-memory payload and detected the standard EICAR
test payload through the file-service Docker network. Both hosts subsequently
reported zero monitoring errors. Snapshot `20261223T002155Z` was encrypted,
uploaded, verified and restored to standby after the configuration update.
The current standby certificate expires on March 21, 2027 at 01:41 Moscow time.

## Owner backup controls

The owner Infrastructure page submits asynchronous jobs through `owner-control/`.
The API has write access to this spool through a dedicated shared group. The host
agent runs as the deployment account with Docker access. Supported operations are
fixed in code. The API container receives no Docker socket or SSH credentials.

Create `owner-control/{jobs,uploads,exports,imports}` with group `OWNER_CONTROL_GID`
and mode 2770 before starting the API. Run `owner_backup_agent.py` and
`owner_backup_agent.py --jobs` every minute on the primary. Run
`owner_backup_agent.py --standby` every minute on the standby. Status and restore
requests are exchanged through the existing encrypted backup remote. The standby
validates request age, snapshot IDs, backup checksums and its inactive state.

Create, verify, export, import and restore jobs have durable queued/running/result
states. Interrupted jobs require an explicit retry. The page refreshes every 15
seconds and marks host status older than three minutes as unknown. Exports expire
after 24 hours. An exported tar.gz contains database dumps, application data and
credentials. Document objects and executable images remain in encrypted remote
storage. Browser imports accept archives up to 24 MiB, expanded to at most 256 MiB,
and must match a retained server snapshot. Links, duplicate entries and arbitrary
paths in uploaded archives are rejected. Export, download, import and restore
require a fresh owner session.

A restore targets the inactive standby and requires the owner to type
`ВОССТАНОВИТЬ РЕЗЕРВ`. It sets `~/crm-restore/manual-hold` so the next scheduled
refresh preserves the selected point. The owner can resume automatic refreshing
from the same page. Production failover remains a separate manual operation.
