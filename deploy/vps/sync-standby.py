#!/usr/bin/env python3
"""Refresh an inactive standby from a verified encrypted database snapshot."""
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.request
from uuid import uuid4
from backup_images import image_id, prepare_images, tag_images
from backup_cleanup import cleanup_restore

IMAGE = "rclone/rclone@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134"
PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path.home() / "crm-restore"


def run(args, **kwargs):
    return subprocess.run(args, check=True, timeout=900, **kwargs)


def sql(service, user, statement):
    run(["docker", "compose", "exec", "-T", service, "psql", "-v", "ON_ERROR_STOP=1",
         "-U", user, "-d", "postgres", "-c", statement], stdout=subprocess.DEVNULL)


def wait_ready():
    for _ in range(60):
        try:
            with urllib.request.urlopen("http://127.0.0.1:8787/ready", timeout=3) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError("Restored CRM readiness check failed")


def restore(latest, remote):
    snapshot = ROOT / latest
    snapshot.mkdir(mode=0o700, exist_ok=True)
    run(remote + ["copy", f"backup:database/{latest}", f"/restore/{latest}"])
    run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=snapshot)
    images = prepare_images(snapshot, remote, ROOT)
    original_images = [{'tag': record['tag'], 'id': image_id(record['tag'])} for record in images]
    if (snapshot / "ufs.env").read_bytes() != (PROJECT / "secrets/ufs.env").read_bytes():
        raise RuntimeError("File service configuration changed; update standby credentials first")
    suffix = uuid4().hex[:12]
    stages = []
    swapped = []
    stopped = False
    journal = ROOT / "restore-in-progress"
    original_env = (PROJECT / ".env").read_bytes()
    try:
        for user, service, filename in [("crm", "crm-postgres", "crm.dump"),
                                        ("ufs", "ufs-postgres", "ufs.dump")]:
            name = f"{user}_restore_{suffix}"
            sql(service, user, f'CREATE DATABASE "{name}" OWNER "{user}"')
            stages.append((user, service, name))
            with (snapshot / filename).open("rb") as source:
                run(["docker", "compose", "exec", "-T", service, "pg_restore",
                     "--exit-on-error", "--no-owner", "-U", user, "-d", name], stdin=source)
        volume = f"telegram-crm_restore_{latest.lower()}_{suffix}"
        run(["docker", "volume", "create", volume], stdout=subprocess.DEVNULL)
        run(["docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{volume}:/restore",
             "-v", f"{snapshot}:/snapshot:ro", "postgres:16-alpine", "-c",
             "tar -xzf /snapshot/app-data.tar.gz -C /restore && chown -R 10001:10001 /restore"])
        # A crash during replacement must never overwrite the previous recovery point
        # on the next scheduled run. The journal requires operator recovery.
        with journal.open('w') as destination:
            json.dump({'snapshot': latest, 'previous_environment': original_env.decode(),
                       'previous_images': original_images, 'staging_databases': stages,
                       'new_volume': volume}, destination)
            destination.flush()
            os.fsync(destination.fileno())
        stopped = True
        run(["docker", "compose", "stop", "crm-api", "file-service"])
        for user, service, name in stages:
            sql(service, user, f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                f"WHERE datname IN ('{user}', '{user}_previous') AND pid <> pg_backend_pid()")
            sql(service, user, f'DROP DATABASE IF EXISTS "{user}_previous"')
            sql(service, user, f'ALTER DATABASE "{user}" RENAME TO "{user}_previous"; '
                f'ALTER DATABASE "{name}" RENAME TO "{user}"')
            swapped.append((user, service, name))
        env = PROJECT / ".env"
        lines = [line for line in env.read_text().splitlines()
                 if not line.startswith("STANDBY_APP_DATA_VOLUME=")]
        temporary = PROJECT / ".env.standby.tmp"
        temporary.write_text("\n".join(lines + [f"STANDBY_APP_DATA_VOLUME={volume}"]) + "\n")
        temporary.replace(env)
        tag_images(images)
        run(["docker", "compose", "up", "-d", "--no-build", "crm-api", "file-service"])
        wait_ready()
        run(["docker", "compose", "exec", "-T", "file-service", "curl", "-fsS",
             "http://127.0.0.1:8090/internal/v1/health/ready"], stdout=subprocess.DEVNULL)
        marker = ROOT / ".restored-snapshot.tmp"
        marker.write_text(latest + "\n")
        marker.replace(ROOT / "restored-snapshot")
        journal.unlink()
        print(f"Standby refreshed and verified: {latest}")
    except Exception:
        if stopped:
            run(["docker", "compose", "stop", "crm-api", "file-service"])
            for user, service, name in reversed(swapped):
                sql(service, user, f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    f"WHERE datname = '{user}' AND pid <> pg_backend_pid()")
                sql(service, user, f'ALTER DATABASE "{user}" RENAME TO "{name}"; '
                    f'ALTER DATABASE "{user}_previous" RENAME TO "{user}"')
            (PROJECT / ".env").write_bytes(original_env)
            tag_images(original_images)
            run(["docker", "compose", "up", "-d", "--no-build", "crm-api", "file-service"])
            wait_ready()
            journal.unlink(missing_ok=True)
        raise
    finally:
        if not journal.exists():
            for user, service, name in stages:
                sql(service, user, f'DROP DATABASE IF EXISTS "{name}"')


def main(selected=None):
    os.umask(0o077)
    os.chdir(PROJECT)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT / ".standby.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if selected else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        if selected is None and (ROOT / 'manual-hold').exists():
            print('Scheduled refresh paused after manual restore')
            return False
        if (ROOT / 'restore-in-progress').exists():
            raise RuntimeError('Interrupted restore requires recovery before another refresh')
        if "compose-standby.yml" not in (PROJECT / ".env").read_text() or (ROOT / "promoted").exists():
            raise RuntimeError("Standby refresh is disabled on an active server")
        running = subprocess.check_output(["docker", "compose", "ps", "--services", "--status", "running"], text=True).splitlines()
        writers = {"telegram-service", "crm-dialog-worker", "notification-worker",
                   "telegram-file-archive", "file-service-worker"}
        if writers.intersection(running):
            raise RuntimeError("Active workers detected; refusing standby refresh")
        remote = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
                  "-v", f"{PROJECT}/secrets/rclone.conf:/config/rclone/rclone.conf:ro",
                  "-v", f"{ROOT}:/restore", IMAGE, "--log-level", "ERROR", "--stats", "0"]
        latest = selected or subprocess.check_output(remote + ["cat", "backup:latest-verified"], text=True).strip()
        if not re.fullmatch(r"\d{8}T\d{6}Z", latest):
            raise RuntimeError("Invalid remote snapshot identifier")
        stamp = datetime.strptime(latest, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if selected is None and (datetime.now(timezone.utc) - stamp).total_seconds() > 25200:
            raise RuntimeError("Remote verified backup is older than seven hours")
        if selected:
            (ROOT / "manual-hold").write_text(selected + "\n")
        marker = ROOT / "restored-snapshot"
        if marker.exists() and marker.read_text().strip() == latest:
            print(f"Standby already has snapshot: {latest}")
            return True
        restore(latest, remote)
        cleanup_restore(ROOT, latest)
        return True


if __name__ == "__main__":
    failure = ROOT / 'sync-failure'
    try:
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--snapshot")
        completed = main(parser.parse_args().snapshot)
    except Exception:
        ROOT.mkdir(mode=0o700, exist_ok=True)
        failure.write_text(datetime.now(timezone.utc).isoformat())
        raise
    else:
        if completed:
            failure.unlink(missing_ok=True)
