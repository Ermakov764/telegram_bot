import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

spec = importlib.util.spec_from_file_location('backup_images', Path(__file__).parents[1] / 'deploy/vps/backup_images.py')
images = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = images
spec.loader.exec_module(images)
DIGEST = 'sha256:' + 'a' * 64


def records(content):
    import hashlib
    return [dict(tag=tag, id=DIGEST, archive=images.archive_name(DIGEST),
                 sha256=hashlib.sha256(content).hexdigest(), size=len(content))
            for tag in images.SERVICES.values()]


def test_invalid_manifest_is_rejected():
    data = records(b'archive')
    data[0]['archive'] = '../escape.tar'
    with pytest.raises(ValueError):
        images.validate_records(data)
    with pytest.raises(ValueError):
        images.validate_records([])


def test_existing_images_need_no_download(tmp_path, monkeypatch):
    data = records(b'archive')
    (tmp_path / 'images.json').write_text(json.dumps(data))
    monkeypatch.setattr(images, 'image_id', lambda reference: reference)
    monkeypatch.setattr(images.subprocess, 'run', lambda *args, **kwargs: pytest.fail('unexpected download'))
    assert images.prepare_images(tmp_path, ['remote'], tmp_path) == data


@pytest.mark.parametrize('corrupt', [False, True])
def test_missing_image_is_verified_before_loading(tmp_path, monkeypatch, corrupt):
    data = records(b'archive')
    (tmp_path / 'images.json').write_text(json.dumps(data))
    loaded = []

    def inspect(reference):
        if not loaded:
            raise subprocess.CalledProcessError(1, ['inspect'])
        return DIGEST

    def run(command, **kwargs):
        if command[0] == 'remote':
            destination = tmp_path / 'images' / Path(command[-1]).name
            destination.write_bytes(b'corrupt' if corrupt else b'archive')
        elif command[:2] == ['docker', 'load']:
            loaded.append(command)
        else:
            pytest.fail(str(command))

    monkeypatch.setattr(images, 'image_id', inspect)
    monkeypatch.setattr(images.subprocess, 'run', run)
    if corrupt:
        with pytest.raises(RuntimeError, match='checksum'):
            images.prepare_images(tmp_path, ['remote'], tmp_path)
        assert not loaded
    else:
        assert images.prepare_images(tmp_path, ['remote'], tmp_path) == data
        assert len(loaded) == 1
    assert not list((tmp_path / 'images').glob('*.pending'))


def test_old_snapshot_can_recover_with_installed_image(tmp_path, monkeypatch):
    (tmp_path / 'image-id.txt').write_text(DIGEST)
    monkeypatch.setattr(images, 'image_id', lambda ref: ref)
    assert images.prepare_images(tmp_path, [], tmp_path) == [{'tag': 'telegram-crm:local', 'id': DIGEST}]


def test_export_uses_running_digest_and_reuses_archive(tmp_path, monkeypatch):
    exported = []

    def run(command, **kwargs):
        exported.append(command[-1])
        Path(command[3]).write_bytes(b'archive')

    monkeypatch.setattr(images.subprocess, 'run', run)
    selected = [{'tag': 'telegram-crm:local', 'id': DIGEST}]
    first = images.export_images(tmp_path, selected)
    assert first == images.export_images(tmp_path, selected)
    assert exported == [DIGEST]
