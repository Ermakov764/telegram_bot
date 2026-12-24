import io
from pathlib import Path
import sys
import tarfile
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from bot import owner_backup_control as control

sys.path.insert(0, str(Path(__file__).parents[1] / 'deploy/vps'))
import owner_backup_agent as agent
sys.path.pop(0)


@pytest.fixture
def spool(tmp_path, monkeypatch):
    monkeypatch.setattr(control, 'ROOT', tmp_path)
    (tmp_path / 'jobs').mkdir()
    control.write_json(tmp_path / 'status.json', {'updated_at': time.time()})
    return tmp_path


def test_queue_deduplicates_and_blocks_concurrent_operations(spool):
    first = control.enqueue('create', 1)
    assert control.enqueue('create', 1) == first
    with pytest.raises(HTTPException) as error:
        control.enqueue('export', 1, '20261224T000000Z')
    assert error.value.status_code == 409
    first['state'] = 'waiting'
    control.write_json(spool / 'jobs' / (first['id'] + '.json'), first)
    with pytest.raises(HTTPException):
        control.enqueue('resume', 1)


def test_queue_rejects_stale_status_and_paths(spool):
    with pytest.raises(HTTPException):
        control.enqueue('export', 1, '../secret')
    control.write_json(spool / 'status.json', {'updated_at': 0})
    with pytest.raises(HTTPException) as error:
        control.enqueue('create', 1)
    assert error.value.status_code == 503


@pytest.mark.parametrize('name,kind', [('../escape',tarfile.REGTYPE),('crm.dump',tarfile.SYMTYPE)])
def test_import_rejects_unsafe_entries(tmp_path, name, kind):
    archive = tmp_path / 'upload.tar.gz'
    with tarfile.open(archive, 'w:gz') as output:
        entry = tarfile.TarInfo(name)
        entry.type = kind
        output.addfile(entry, io.BytesIO())
    with pytest.raises(ValueError):
        agent.imported_snapshot(archive, tmp_path / 'target')
    assert not (tmp_path / 'escape').exists()


def test_import_manifest_requires_full_backup(tmp_path):
    (tmp_path / 'SHA256SUMS').write_text('a' * 64 + '  crm.dump\n')
    with pytest.raises(ValueError, match='Incomplete'):
        agent.validate_snapshot(tmp_path)


def test_completed_remote_job_updates_local_state(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, 'CONTROL', tmp_path)
    (tmp_path / 'jobs').mkdir()
    ident = 'a' * 32
    job = dict(id=ident, state='waiting', started_at=time.time())
    agent.write(tmp_path / 'jobs' / (ident + '.json'), job)
    agent.write(tmp_path / 'standby.json', {'result':{'id':ident,'state':'ready'}})
    agent.process_jobs()
    assert agent.read(tmp_path / 'jobs' / (ident + '.json'))['state'] == 'ready'


def test_backup_routes_require_owner():
    from bot.superuser_api import router, backup_upload_user
    from bot.owner_access_api import owner_user
    routes = [route for route in router.routes if '/system/backups' in route.path]
    assert len(routes) >= 8
    for route in routes:
        assert any(dependency.call in (owner_user, backup_upload_user)
                   for dependency in route.dependant.dependencies)


def test_restore_confirmation_is_required(monkeypatch):
    import asyncio
    from bot import superuser_api
    monkeypatch.setattr('bot.owner_access_api._fresh_owner_session', lambda request: None)
    with pytest.raises(HTTPException) as error:
        asyncio.run(superuser_api.restore_backup('20261224T000000Z',
                    superuser_api.BackupRestoreIn(confirmation=''), SimpleNamespace(), SimpleNamespace(telegram_id=1)))
    assert error.value.status_code == 422
