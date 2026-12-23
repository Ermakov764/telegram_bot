#!/usr/bin/env python3
"""Refresh an inactive standby from a verified encrypted database snapshot."""
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.request
from uuid import uuid4

IMAGE = "rclone/rclone@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134"
PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path.home() / "crm-restore"


def run(args, **kwargs):
    return subprocess.run(args, check=True, timeout=900, **kwargs)


def sql(service, user, statement):
    run(["docker", "compose", "exec", "-T", service, "psql", "-v", "ON_ERROR_STOP=1",
         "-U", user, "-d", "postgres", "-c", statement], stdout=subprocess.DEVNULL)


def restore(latest, remote):
    snapshot = ROOT / latest
    snapshot.mkdir(mode=0o700, exist_ok=True)
    run(remote + ["copy", f"backup:database/{latest}", f"/restore/{latest}"])
    run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=snapshot)
    expected_image = (snapshot / "image-id.txt").read_text().strip()
    current_image = subprocess.check_output([
        "docker", "image", "inspect", "telegram-crm:local", "--format", "{{.Id}}",
    ], text=True).strip()
    if expected_image != current_image:
        raise RuntimeError("Standby image must be updated before restoring this snapshot")
    if (snapshot / "ufs.env").read_bytes() != (PROJECT / "secrets/ufs.env").read_bytes():
        raise RuntimeError("File service configuration changed; update standby credentials first")
    suffix = uuid4().hex[:12]
    stages = []
    swapped = []
    stopped = False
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
        run(["docker", "compose", "stop", "crm-api", "file-service"])
        stopped = True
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
        run(["docker", "compose", "up", "-d", "--no-build", "crm-api", "file-service"])
        for _ in range(60):
            try:
                with urllib.request.urlopen("http://127.0.0.1:8787/ready", timeout=3) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(2)
        else:
            raise RuntimeError("Restored CRM readiness check failed")
        run(["docker", "compose", "exec", "-T", "file-service", "curl", "-fsS",
             "http://127.0.0.1:8090/internal/v1/health/ready"], stdout=subprocess.DEVNULL)
        marker = ROOT / ".restored-snapshot.tmp"
        marker.write_text(latest + "\n")
        marker.replace(ROOT / "restored-snapshot")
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
            run(["docker", "compose", "up", "-d", "--no-build", "crm-api", "file-service"])
        raise
    finally:
        for user, service, name in stages:
            sql(service, user, f'DROP DATABASE IF EXISTS "{name}"')


def main():
    os.umask(0o077)
    os.chdir(PROJECT)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT / ".standby.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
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
        latest = subprocess.check_output(remote + ["cat", "backup:latest-verified"], text=True).strip()
        if not re.fullmatch(r"\d{8}T\d{6}Z", latest):
            raise RuntimeError("Invalid remote snapshot identifier")
        stamp = datetime.strptime(latest, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - stamp).total_seconds() > 25200:
            raise RuntimeError("Remote verified backup is older than seven hours")
        marker = ROOT / "restored-snapshot"
        if marker.exists() and marker.read_text().strip() == latest:
            print(f"Standby already has snapshot: {latest}")
            return
        restore(latest, remote)


if __name__ == "__main__":
    main()
