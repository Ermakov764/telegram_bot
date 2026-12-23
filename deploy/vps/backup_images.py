"""Versioned Docker artifacts shared by backup creation and standby restore."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

SERVICES = {
    'crm-api': 'telegram-crm:local',
    'file-service': 'telegram-crm-files:local',
    'telegram-service': 'telegram-service:local',
}


def output(args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def checksum(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def image_id(reference):
    return output(['docker', 'image', 'inspect', reference, '--format', '{{.Id}}'])


def running_images():
    records = []
    for service, tag in SERVICES.items():
        container = output(['docker', 'compose', 'ps', '-aq', service])
        if not container or '\n' in container:
            raise RuntimeError(f'Expected one container for {service}')
        digest = output(['docker', 'inspect', container, '--format', '{{.Image}}'])
        records.append({'tag': tag, 'id': digest})
    return records


def archive_name(digest):
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError('Invalid Docker image digest')
    return digest.removeprefix('sha256:') + '.tar'


def export_images(root, records):
    directory = root / 'images'
    directory.mkdir(mode=0o700, exist_ok=True)
    result = []
    for record in records:
        name = archive_name(record['id'])
        archive = directory / name
        if not archive.exists():
            temporary = archive.with_suffix('.tmp')
            try:
                subprocess.run(['docker', 'save', '-o', str(temporary), record['id']],
                               check=True, timeout=900)
                temporary.replace(archive)
            finally:
                temporary.unlink(missing_ok=True)
        result.append(dict(record, archive=name, sha256=checksum(archive),
                           size=archive.stat().st_size))
    return result


def validate_records(records):
    if {record['tag'] for record in records} != set(SERVICES.values()) or len(records) != len(SERVICES):
        raise ValueError('Backup must contain all application images')
    for record in records:
        if record['archive'] != archive_name(record['id']):
            raise ValueError('Invalid image archive name')
        if not re.fullmatch(r'[0-9a-f]{64}', record['sha256']) or record['size'] <= 0:
            raise ValueError('Invalid image archive checksum or size')
    return records


def prepare_images(snapshot, remote, root):
    manifest = snapshot / 'images.json'
    if not manifest.exists():
        # Old snapshots remain usable when their original image is installed.
        expected = (snapshot / 'image-id.txt').read_text().strip()
        archive_name(expected)
        image_id(expected)
        return [{'tag': 'telegram-crm:local', 'id': expected}]
    records = validate_records(json.loads(manifest.read_text()))
    directory = root / 'images'
    directory.mkdir(mode=0o700, exist_ok=True)
    for record in records:
        try:
            if image_id(record['id']) == record['id']:
                continue
        except subprocess.CalledProcessError:
            pass
        archive = directory / record['archive']
        temporary = archive.with_suffix('.pending')
        try:
            subprocess.run(remote + ['copyto', f"backup:images/{record['archive']}",
                                     f'/restore/images/{temporary.name}'], check=True, timeout=900)
            if temporary.stat().st_size != record['size'] or checksum(temporary) != record['sha256']:
                raise RuntimeError('Downloaded Docker image failed checksum verification')
            temporary.replace(archive)
            subprocess.run(['docker', 'load', '-i', str(archive)], check=True, timeout=900)
            if image_id(record['id']) != record['id']:
                raise RuntimeError('Imported Docker image digest mismatch')
        finally:
            temporary.unlink(missing_ok=True)
    return records


def tag_images(records):
    for record in records:
        subprocess.run(['docker', 'tag', record['id'], record['tag']], check=True, timeout=30)


if __name__ == '__main__':
    import sys
    root, snapshot = map(Path, sys.argv[1:])
    records = export_images(root, json.loads((snapshot / 'running-images.json').read_text()))
    (snapshot / 'images.json').write_text(json.dumps(records, indent=2) + '\n')
