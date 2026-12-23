"""Bound local recovery scratch space while preserving retained remote backups."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess

STAMP = re.compile(r'\d{8}T\d{6}Z')
VOLUME = re.compile(r'telegram-crm_restore_\d{8}t\d{6}z_[0-9a-f]{12}')


def cleanup_restore(root, latest):
    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
    for directory in root.iterdir():
        if directory.is_dir() and STAMP.fullmatch(directory.name) and directory.name != latest:
            stamp = datetime.strptime(directory.name, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)
            if stamp < cutoff:
                shutil.rmtree(directory)
    volumes = subprocess.check_output(['docker', 'volume', 'ls', '-q'], text=True, timeout=30).splitlines()
    candidates = sorted(name for name in volumes if VOLUME.fullmatch(name))
    for name in candidates[:-2]:
        # Docker refuses removal if any container still references this volume.
        result = subprocess.run(['docker', 'volume', 'rm', name], capture_output=True, timeout=30)
        if result.returncode:
            print(f'Retaining referenced restore volume: {name}')
    cleanup_images(root)


def cleanup_images(root):
    referenced = set()
    for directory in root.iterdir():
        if directory.is_dir() and STAMP.fullmatch(directory.name):
            manifest = directory / 'images.json'
            if manifest.exists():
                referenced.update(record['archive'] for record in json.loads(manifest.read_text()))
    for archive in (root / 'images').glob('*.tar'):
        if re.fullmatch(r'[0-9a-f]{64}\.tar', archive.name) and archive.name not in referenced:
            archive.unlink()


if __name__ == '__main__':
    import sys
    cleanup_images(Path(sys.argv[1]))
