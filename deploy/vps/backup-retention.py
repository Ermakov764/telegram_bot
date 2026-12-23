#!/usr/bin/env python3
"""Retain verified remote database snapshots using daily and monthly buckets."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess

IMAGE = "rclone/rclone@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134"
STAMP = re.compile(r"\d{8}T\d{6}Z")


def retained_snapshots(names, now):
    keep = set()
    days, months = set(), set()
    month_boundary = now.year * 12 + now.month - 6
    for name in sorted(names, reverse=True):
        stamp = datetime.strptime(name, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        day = stamp.date()
        month = (stamp.year, stamp.month)
        if stamp >= now - timedelta(days=7):
            keep.add(name)
        elif stamp >= now - timedelta(days=30) and day not in days:
            keep.add(name)
        elif stamp.year * 12 + stamp.month > month_boundary and month not in months:
            keep.add(name)
        days.add(day)
        months.add(month)
    if names:
        keep.add(max(names))
    return keep


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[2]
    marker = Path.home() / "crm-backups/offsite-last-success"
    latest = marker.read_text().strip()
    if not STAMP.fullmatch(latest):
        raise SystemExit("Invalid backup success marker")
    now = datetime.now(timezone.utc)
    verified = datetime.strptime(latest, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    if now - verified > timedelta(hours=7):
        raise SystemExit("Retention requires a recent verified backup")
    run = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
           "-v", f"{project}/secrets/rclone.conf:/config/rclone/rclone.conf:ro",
           IMAGE, "--log-level", "ERROR", "--stats", "0"]
    listing = subprocess.check_output(run + ["lsjson", "backup:database", "--dirs-only"], text=True)
    names = [item["Name"] for item in json.loads(listing) if STAMP.fullmatch(item["Name"])]
    if latest not in names:
        raise SystemExit("Verified backup is missing from remote listing")
    # Check that the retained recovery point has a manifest before pruning.
    manifest = subprocess.check_output(run + ["cat", f"backup:database/{latest}/SHA256SUMS"], text=True)
    if "crm.dump" not in manifest or "environment.env" not in manifest:
        raise SystemExit("Latest backup manifest is incomplete")
    keep = retained_snapshots(names, now) | {latest}
    remove = sorted(set(names) - keep)
    print(json.dumps({"retained": len(keep), "remove": remove, "apply": args.apply}))
    if args.apply:
        for name in remove:
            subprocess.run(run + ["purge", f"backup:database/{name}"], check=True, timeout=600)


if __name__ == "__main__":
    main()
