#!/usr/bin/env python3
"""Restricted host-side backup jobs and infrastructure snapshots for the owner UI."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import time

PROJECT = Path(__file__).resolve().parents[2]
CONTROL = PROJECT / 'owner-control'
BACKUPS = Path.home() / 'crm-backups'
RESTORE = Path.home() / 'crm-restore'
STAMP = re.compile(r'\d{8}T\d{6}Z')
ID = re.compile(r'[0-9a-f]{32}')
IMAGE = 'rclone/rclone@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134'
ALLOWED = {'crm.dump', 'ufs.dump', 'app-data.tar.gz', 'environment.env', 'ufs.env',
           'docker-compose.yml', 'compose-vps.yml', 'compose-s3.yml', 'freshclam.conf',
           'image-id.txt', 'images.json', 'running-images.json', 'SHA256SUMS'}


def run(args, timeout=900, **kwargs):
    return subprocess.run(args, check=True, timeout=timeout, **kwargs)


def read(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False))
    temporary.chmod(0o660)
    temporary.replace(path)


def remote(*args, capture=False):
    command = ['docker', 'run', '--rm', '--user', f'{os.getuid()}:{os.getgid()}',
               '-v', f'{PROJECT}/secrets/rclone.conf:/config/rclone/rclone.conf:ro',
               '-v', f'{CONTROL}:/control', '-v', f'{BACKUPS}:/backups',
               IMAGE, '--log-level', 'ERROR', '--stats', '0', '--contimeout', '10s',
               '--timeout', '60s', '--retries', '2'] + list(args)
    result = run(command, capture_output=capture, text=capture)
    return result.stdout.strip() if capture else None


def probe():
    spec = importlib.util.spec_from_file_location('host_monitor', PROJECT / 'deploy/vps/monitor.py')
    monitor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(monitor)
    config = read(PROJECT / 'secrets/monitor.json', {})
    errors = monitor.collect(config)
    items = []
    measured = datetime.now(timezone.utc).isoformat()
    for service in config['services']:
        try:
            info = json.loads(subprocess.check_output(['docker', 'inspect', '--format', '{{json .State}}', service], text=True, timeout=10))
            good = info['Running'] and info.get('Health', {}).get('Status', 'healthy') == 'healthy'
            items.append(dict(name=service.removeprefix('telegram-crm-'), status='healthy' if good else 'unavailable',
                              detail=info.get('Status', ''), measured_at=measured))
        except (ValueError, subprocess.SubprocessError):
            items.append(dict(name=service, status='unknown', detail='Проверка недоступна', measured_at=measured))
    items.append(dict(name=config['name'], status='degraded' if errors else 'healthy',
                      detail='; '.join(errors) if errors else 'Диск, TLS, сервисы и возраст копии проверены', measured_at=measured))
    return dict(items=items, errors=errors, updated_at=time.time())


def validate_snapshot(snapshot):
    manifest = snapshot / 'SHA256SUMS'
    expected = {}
    for line in manifest.read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        name = name.lstrip('* ')
        if name not in ALLOWED or not re.fullmatch(r'[0-9a-f]{64}', digest) or name in expected:
            raise ValueError('Invalid snapshot manifest')
        expected[name] = digest
    if not {'crm.dump', 'ufs.dump', 'app-data.tar.gz', 'image-id.txt', 'environment.env', 'ufs.env'} <= expected.keys():
        raise ValueError('Incomplete snapshot')
    for name, digest in expected.items():
        with (snapshot / name).open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() != digest:
                raise ValueError('Snapshot checksum mismatch')
    return expected


def imported_snapshot(archive, target):
    """Accept only regular, bounded files. Never extract paths supplied by a user."""
    target.mkdir(mode=0o700)
    size = 0
    seen = set()
    with tarfile.open(archive, 'r:gz') as source:
        for member in source:
            if member.name not in ALLOWED or not member.isfile() or member.name in seen:
                raise ValueError('Unsupported archive entry')
            seen.add(member.name)
            size += member.size
            if size > 256 * 1024 * 1024:
                raise ValueError('Expanded archive exceeds limit')
            with source.extractfile(member) as content, (target / member.name).open('xb') as destination:
                while chunk := content.read(1024 * 1024):
                    destination.write(chunk)
    validate_snapshot(target)


def snapshot_path(name):
    if not STAMP.fullmatch(name):
        raise ValueError('Invalid snapshot identifier')
    target = BACKUPS / name
    target.mkdir(mode=0o700, exist_ok=True)
    remote('copy', f'backup:database/{name}', f'/backups/{name}')
    validate_snapshot(target)
    return target


def catalog():
    listing = json.loads(remote('lsjson', 'backup:database', '--dirs-only', capture=True))
    result = []
    for item in sorted(listing, key=lambda row: row['Name'], reverse=True):
        name = item['Name']
        if not STAMP.fullmatch(name):
            continue
        result.append(dict(id=name, created_at=datetime.strptime(name, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).isoformat(),
                           verify_state='published', state='ready'))
    return result


def publish_primary():
    previous = read(CONTROL / 'status.json', {})
    data = probe()
    try:
        data['backups'] = catalog()
        remote('copyto', 'backup:owner-control/standby.json', '/control/standby.json')
        standby = read(CONTROL / 'standby.json', {})
        data['standby'] = standby
        if time.time() - standby.get('updated_at', 0) > 180:
            data['items'].append(dict(name='Резервный сервер', status='unknown', detail='Нет свежего отчёта резервного сервера'))
        else:
            data['items'].extend(dict(item, name='Резерв · ' + item['name']) for item in standby.get('items', []))
        data['items'].append(dict(name='Хранилище резервных копий', status='healthy', detail='Список копий получен из зашифрованного хранилища'))
    except (subprocess.SubprocessError, ValueError):
        data['backups'] = previous.get('backups', [])
        data['standby'] = previous.get('standby', {})
        data['items'].append(dict(name='Хранилище резервных копий', status='unavailable', detail='Обновление данных не удалось'))
    try:
        remote('lsf', 'primary:', '--max-depth', '1', capture=True)
        data['items'].append(dict(name='Основное S3-хранилище', status='healthy', detail='Доступ к объектам проверен'))
    except subprocess.SubprocessError:
        data['items'].append(dict(name='Основное S3-хранилище', status='unavailable', detail='Не удалось проверить доступ'))
    marker = BACKUPS / 'offsite-last-success'
    data['last_verified'] = marker.read_text().strip() if marker.exists() else None
    write(CONTROL / 'status.json', data)


def perform(job):
    action = job['action']
    if action == 'create':
        # Wait for the scheduled run if it already holds the same backup lock.
        run(['bash', 'deploy/vps/offsite-backup.sh'], timeout=5400, env=dict(os.environ, CRM_BACKUP_WAIT='1'))
        job['snapshot'] = (BACKUPS / 'offsite-last-success').read_text().strip()
    elif action in {'verify', 'export'}:
        snapshot = snapshot_path(job['snapshot'])
        if action == 'export':
            archive = CONTROL / 'exports' / (job['id'] + '.tar.gz')
            temporary = archive.with_suffix('.pending')
            with tarfile.open(temporary, 'w:gz') as output:
                for name in sorted(validate_snapshot(snapshot).keys() | {'SHA256SUMS'}):
                    output.add(snapshot / name, arcname=name)
            temporary.chmod(0o640)
            temporary.replace(archive)
        job['verify_state'] = 'passed'
    elif action == 'import':
        upload = job['upload_id']
        if not ID.fullmatch(upload):
            raise ValueError('Invalid upload identifier')
        directory = CONTROL / 'imports' / upload
        imported_snapshot(CONTROL / 'uploads' / (upload + '.tar.gz'), directory)
        # A browser-uploaded archive must match a previously published snapshot.
        # This keeps uploaded environment files and image manifests untrusted.
        digest = hashlib.sha256((directory / 'SHA256SUMS').read_bytes()).hexdigest()
        for row in catalog():
            original = remote('cat', f"backup:database/{row['id']}/SHA256SUMS", capture=True)
            if hashlib.sha256((original + '\n').encode()).hexdigest() == digest:
                job['snapshot'] = row['id']
                job['verify_state'] = 'passed'
                break
        else:
            raise ValueError('Archive does not match a retained server backup')
    elif action in {'restore', 'resume'}:
        if action == 'restore':
            snapshot_path(job['snapshot'])
        write(CONTROL / 'request.json', dict(id=job['id'], action=action, snapshot=job.get('snapshot', ''), created_at=time.time()))
        remote('copyto', '/control/request.json', 'backup:owner-control/request.json')
        job['state'] = 'waiting'
    else:
        raise ValueError('Unsupported backup action')


def process_jobs():
    for path in sorted((CONTROL / 'jobs').glob('*.json')):
        job = read(path, {})
        if not ID.fullmatch(path.stem) or job.get('id') != path.stem:
            continue
        if job.get('state') == 'waiting':
            standby = read(CONTROL / 'standby.json', {})
            result = standby.get('result', {})
            if result.get('id') == job['id']:
                job.update(state=result['state'], completed_at=time.time(), error=result.get('error'))
                write(path, job)
            elif time.time() - job.get('started_at', 0) > 3600:
                job.update(state='failed', error='Резерв не подтвердил операцию за час')
                write(path, job)
            continue
        if job.get('state') == 'running':
            job.update(state='failed', error='Операция прервана. Проверьте результат перед повтором.')
            write(path, job)
        if job.get('state') != 'queued':
            continue
        job.update(state='running', started_at=time.time())
        write(path, job)
        try:
            perform(job)
            if job['state'] == 'running':
                job['state'] = 'ready'
        except Exception as error:
            job.update(state='failed', error='Операция не выполнена. Тип ошибки ' + type(error).__name__)
            print('Backup job failed', job['id'], type(error).__name__, flush=True)
        job['completed_at'] = time.time()
        write(path, job)


def standby_tick():
    local = read(CONTROL / 'standby-result.json', {})
    try:
        remote('copyto', 'backup:owner-control/request.json', '/control/request.json')
        request = read(CONTROL / 'request.json', {})
    except subprocess.SubprocessError:
        request = {}
    if request.get('id') != local.get('id') and ID.fullmatch(request.get('id', '')):
        local = dict(id=request['id'], state='failed')
        try:
            if time.time() - request['created_at'] > 3600:
                raise ValueError('Expired restore request')
            if request['action'] == 'restore':
                if not STAMP.fullmatch(request.get('snapshot', '')):
                    raise ValueError('Invalid snapshot identifier')
                run(['python3', 'deploy/vps/sync-standby.py', '--snapshot', request['snapshot']], timeout=2700)
                if (RESTORE / 'restored-snapshot').read_text().strip() != request['snapshot']:
                    raise RuntimeError('Standby did not confirm the requested snapshot')
            elif request['action'] == 'resume':
                (RESTORE / 'manual-hold').unlink(missing_ok=True)
                run(['python3', 'deploy/vps/sync-standby.py'], timeout=2700)
            else:
                raise ValueError('Unsupported standby action')
            local['state'] = 'ready'
        except Exception as error:
            local['error'] = 'Операция резерва не выполнена. Тип ошибки ' + type(error).__name__
        write(CONTROL / 'standby-result.json', local)
    data = probe()
    data['result'] = local
    data['manual_hold'] = (RESTORE / 'manual-hold').exists()
    marker = RESTORE / 'restored-snapshot'
    data['snapshot'] = marker.read_text().strip() if marker.exists() else None
    write(CONTROL / 'standby.json', data)
    remote('copyto', '/control/standby.json', 'backup:owner-control/standby.json')


def main():
    os.umask(0o007)
    os.chdir(PROJECT)
    parser = argparse.ArgumentParser()
    parser.add_argument('--standby', action='store_true')
    parser.add_argument('--jobs', action='store_true')
    args = parser.parse_args()
    for name in ('jobs', 'uploads', 'exports', 'imports'):
        (CONTROL / name).mkdir(mode=0o2770, parents=True, exist_ok=True)
    lock_name = 'agent-jobs.lock' if args.jobs else 'agent-status.lock'
    with (CONTROL / lock_name).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if args.standby:
            standby_tick()
        elif args.jobs:
            process_jobs()
        else:
            publish_primary()
        for directory in (CONTROL / 'imports').iterdir():
            if directory.is_dir() and ID.fullmatch(directory.name) and time.time() - directory.stat().st_mtime > 86400:
                shutil.rmtree(directory)
        # Exported credentials and uploads are short-lived on the shared spool.
        for directory in ('uploads', 'exports'):
            for path in (CONTROL / directory).glob('*.tar.gz'):
                if time.time() - path.stat().st_mtime > 86400:
                    path.unlink()


if __name__ == '__main__':
    main()
