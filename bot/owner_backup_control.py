"""Owner-authorized requests to the host backup worker through a shared spool."""
import fcntl
import json
import os
from pathlib import Path
import re
import time
from uuid import uuid4

from fastapi import HTTPException

ROOT = Path(os.environ.get('OWNER_CONTROL_DIR', '/app/owner-control'))
SNAPSHOT = re.compile(r'(?:\d{8}T\d{6}Z|import_[0-9a-f]{32})')
JOB_ID = re.compile(r'[0-9a-f]{32}')
MAX_UPLOAD = 24 * 1024 * 1024


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False))
    temporary.chmod(0o660)
    temporary.replace(path)


def status():
    data = read_json(ROOT / 'status.json', {})
    if time.time() - data.get('updated_at', 0) > 180:
        data = dict(data, stale=True)
    return data


def jobs():
    return sorted((read_json(path, {}) for path in (ROOT / 'jobs').glob('*.json')),
                  key=lambda row: row.get('created_at', 0), reverse=True)[:30]


def enqueue(action, actor, snapshot='', upload_id=''):
    if action not in {'create', 'verify', 'export', 'restore', 'import', 'resume'}:
        raise HTTPException(422, 'Неизвестное действие')
    if snapshot and not SNAPSHOT.fullmatch(snapshot):
        raise HTTPException(422, 'Некорректный идентификатор копии')
    if upload_id and not JOB_ID.fullmatch(upload_id):
        raise HTTPException(422, 'Некорректный идентификатор загрузки')
    if not ROOT.exists() or status().get('stale'):
        raise HTTPException(503, 'Сервис резервирования недоступен. Повторите позже.')
    with (ROOT / 'queue.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for path in (ROOT / 'jobs').glob('*.json'):
            current = read_json(path, {})
            if current.get('state') in {'queued', 'running', 'waiting'}:
                if current.get('action') == action and current.get('snapshot', '') == snapshot and current.get('upload_id', '') == upload_id:
                    return current
                raise HTTPException(409, 'Дождитесь завершения текущей операции резервирования')
        row = dict(id=uuid4().hex, action=action, actor_id=actor, snapshot=snapshot,
                   upload_id=upload_id, created_at=time.time(), state='queued')
        write_json(ROOT / 'jobs' / (row['id'] + '.json'), row)
        return row
