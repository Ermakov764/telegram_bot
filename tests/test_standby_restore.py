import importlib.util
from pathlib import Path
import sys

import pytest

DIRECTORY = Path(__file__).parents[1] / 'deploy/vps'
sys.path.insert(0, str(DIRECTORY))
spec = importlib.util.spec_from_file_location('standby_sync', DIRECTORY / 'sync-standby.py')
standby = importlib.util.module_from_spec(spec)
spec.loader.exec_module(standby)
sys.path.pop(0)


@pytest.mark.parametrize('healthy', [False, True])
def test_restore_promotes_only_after_health_and_rolls_back_images(tmp_path, monkeypatch, healthy):
    root = tmp_path / 'restore'
    project = tmp_path / 'project'
    root.mkdir()
    (project / 'secrets').mkdir(parents=True)
    original_env = b'COMPOSE_FILE=compose-standby.yml\n'
    (project / '.env').write_bytes(original_env)
    (project / 'secrets/ufs.env').write_text('test')
    latest = '20261224T000000Z'
    snapshot = root / latest
    snapshot.mkdir()
    (snapshot / 'ufs.env').write_text('test')
    for name in ('crm.dump', 'ufs.dump'):
        (snapshot / name).write_bytes(b'dump')
    monkeypatch.setattr(standby, 'ROOT', root)
    monkeypatch.setattr(standby, 'PROJECT', project)
    new = [{'tag': 'telegram-crm:local', 'id': 'new'}]
    monkeypatch.setattr(standby, 'prepare_images', lambda *args: new)
    monkeypatch.setattr(standby, 'image_id', lambda *args: 'old')
    monkeypatch.setattr(standby, 'run', lambda *args, **kwargs: None)
    statements = []
    monkeypatch.setattr(standby, 'sql', lambda service, user, statement: statements.append(statement))
    tagged = []
    monkeypatch.setattr(standby, 'tag_images', tagged.append)
    monkeypatch.setattr(standby.time, 'sleep', lambda *args: None)

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def ready(*args, **kwargs):
        if not healthy and tagged[-1][0]['id'] != 'old':
            raise OSError('unavailable')
        return Response()

    monkeypatch.setattr(standby.urllib.request, 'urlopen', ready)
    if healthy:
        standby.restore(latest, ['remote'])
        assert (root / 'restored-snapshot').read_text().strip() == latest
        assert tagged == [new]
    else:
        with pytest.raises(RuntimeError, match='readiness'):
            standby.restore(latest, ['remote'])
        assert not (root / 'restored-snapshot').exists()
        assert (project / '.env').read_bytes() == original_env
        assert tagged[-1] == [{'tag': 'telegram-crm:local', 'id': 'old'}]
        assert any('crm_previous" RENAME TO "crm' in statement for statement in statements)
    assert not (root / 'restore-in-progress').exists()
