"""PostgreSQL dump/restore rehearsal (UFS-20)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import unquote, urlparse


def _pg_url() -> str:
    raw = (os.environ.get("UFS_DATABASE_URL") or "").replace("postgresql+psycopg://", "postgresql://")
    return raw.strip()


def _parse_pg(url: str) -> dict[str, str]:
    p = urlparse(url)
    return {
        "host": p.hostname or "localhost",
        "port": str(p.port or 5432),
        "user": unquote(p.username or ""),
        "password": unquote(p.password or ""),
        "database": (p.path or "/ufs").lstrip("/"),
    }


def pg_restore_rehearsal(*, dry_run: bool = False, full_restore: bool = True) -> dict:
    """Dump live DB, optionally restore into a temporary database and verify."""
    summary: dict = {"dry_run": dry_run, "full_restore": full_restore, "actions": []}
    db_url = _pg_url()
    pg_dump = shutil.which("pg_dump")
    pg_restore = shutil.which("pg_restore")
    psql = shutil.which("psql")
    createdb = shutil.which("createdb")
    dropdb = shutil.which("dropdb")

    if not db_url.startswith("postgresql") or not pg_dump:
        summary["actions"].append("skipped_no_pg_dump")
        return summary

    meta = _parse_pg(db_url)
    env = {**os.environ}
    if meta["password"]:
        env["PGPASSWORD"] = meta["password"]

    dump = _create_dump(pg_dump, db_url, env, summary)
    if dump is None:
        return summary

    with tempfile.TemporaryDirectory() as tmp:
        dump_path = Path(tmp) / "rehearsal.dump"
        dump_path.write_bytes(dump.stdout)
        listing = subprocess.run(
            ["pg_restore", "--list", str(dump_path)],
            capture_output=True,
            timeout=120,
        )
        if listing.returncode != 0:
            summary["actions"].append("list_failed")
            return summary
        summary["toc_entries"] = len((listing.stdout or b"").splitlines())
        summary["actions"].append("list_ok")

        if dry_run or not full_restore:
            if dry_run:
                summary["actions"].append("restore_dry_run")
            return summary

        if not all([pg_restore, psql, createdb, dropdb]):
            summary["actions"].append("restore_skipped_missing_client")
            return summary

        temp_db = re.sub(r"[^a-z0-9_]", "_", f"ufs_rr_{uuid.uuid4().hex[:10]}")[:48]
        create = subprocess.run(
            [createdb, "-h", meta["host"], "-p", meta["port"], "-U", meta["user"], temp_db],
            capture_output=True,
            timeout=60,
            env=env,
        )
        if create.returncode != 0:
            summary["actions"].append("createdb_failed")
            summary["error"] = (create.stderr or b"").decode("utf-8", errors="replace")[:300]
            return summary

        restore_db_url = (
            f"postgresql://{meta['user']}:{meta['password']}@{meta['host']}:{meta['port']}/{temp_db}"
            if meta["password"]
            else f"postgresql://{meta['user']}@{meta['host']}:{meta['port']}/{temp_db}"
        )
        try:
            _restore_and_verify(pg_restore, psql, restore_db_url, dump_path, env, summary)
        finally:
            subprocess.run(
                [dropdb, "-h", meta["host"], "-p", meta["port"], "-U", meta["user"], "--if-exists", temp_db],
                capture_output=True,
                timeout=60,
                env=env,
            )
            summary["actions"].append("temp_db_dropped")

    return summary


def _restore_and_verify(pg_restore, psql, restore_db_url, dump_path, env, summary):
    restored = subprocess.run(
        [
            pg_restore,
            "--no-owner",
            "--no-acl",
            "-d",
            restore_db_url,
            str(dump_path),
        ],
        capture_output=True,
        timeout=600,
        env=env,
    )
    # pg_restore may exit 1 with warnings; verify tables exist
    verify = subprocess.run(
        [
            psql,
            restore_db_url,
            "-tAc",
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public'",
        ],
        capture_output=True,
        timeout=60,
        env=env,
    )
    table_count = int((verify.stdout or b"0").decode().strip() or "0")
    summary["restored_public_tables"] = table_count
    summary["restore_exit"] = restored.returncode
    summary["actions"].append("restore_ok" if table_count > 0 else "restore_verify_failed")
    if table_count > 0:
        for probe in ("files", "file_versions", "upload_sessions"):
            row = subprocess.run(
                [psql, restore_db_url, "-tAc", f"SELECT COUNT(*) FROM {probe}"],
                capture_output=True,
                timeout=30,
                env=env,
            )
            if row.returncode == 0:
                summary[f"count_{probe}"] = int((row.stdout or b"0").decode().strip() or "0")


def _create_dump(pg_dump, db_url, env, summary):
    dump = subprocess.run(
        [
            pg_dump,
            db_url,
            "--format=custom",
            "--no-owner",
            "--no-acl",
        ],
        capture_output=True,
        timeout=600,
        env=env,
    )
    if dump.returncode != 0 or not dump.stdout:
        summary["actions"].append("dump_failed")
        summary["error"] = (dump.stderr or b"").decode("utf-8", errors="replace")[:500]
        return None

    summary["pg_dump_bytes"] = len(dump.stdout)
    summary["actions"].append("dump_ok")

    return dump
