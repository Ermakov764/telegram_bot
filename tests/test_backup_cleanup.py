import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('backup_cleanup', Path(__file__).parents[1] / 'deploy/vps/backup_cleanup.py')
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


def test_local_cleanup_preserves_references_and_two_recent_volumes(tmp_path, monkeypatch):
    latest = '20261224T000000Z'
    current = tmp_path / latest
    current.mkdir()
    name = 'a' * 64 + '.tar'
    (current / 'images.json').write_text(json.dumps([{'archive': name}]))
    old = tmp_path / '20200101T000000Z'
    old.mkdir()
    images = tmp_path / 'images'
    images.mkdir()
    (images / name).write_bytes(b'current')
    stale = images / ('b' * 64 + '.tar')
    stale.write_bytes(b'old')
    unrelated = images / 'manual.tar'
    unrelated.write_bytes(b'keep')
    volumes = [f'telegram-crm_restore_2026122{day}t000000z_aaaaaaaaaaaa' for day in (1, 2, 3)]
    monkeypatch.setattr(cleanup.subprocess, 'check_output', lambda *args, **kwargs: '\n'.join(volumes + ['unrelated']))
    deleted = []

    def remove(command, **kwargs):
        deleted.append(command[-1])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(cleanup.subprocess, 'run', remove)
    cleanup.cleanup_restore(tmp_path, latest)
    assert current.exists()
    assert not old.exists()
    assert (images / name).exists()
    assert not stale.exists()
    assert unrelated.exists()
    assert deleted == volumes[:1]
