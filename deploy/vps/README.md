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

Scheduled copies currently reside on the same VPS. Independent off-site storage
and backup monitoring remain required for recovery after loss of the server.
The migration operator also keeps a copy outside the VPS on the local workstation.

## File storage and capacity

The migrated environment retains `UFS_ENABLED=0`. Existing attachments are accessed
through their Telegram file identifiers. The UFS services are behind the `ufs`
Compose profile. Configure real object storage, credentials, backup and migration
before enabling them. The development S3Mock configuration must not be used as the
production document store.

All six services restart automatically with Docker. Container logs rotate at
10 MB with three files each. This is a single-server installation with downtime
during a server failure. Load capacity and automatic failover are not established
by the deployment smoke tests.
