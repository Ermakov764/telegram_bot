import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from bot.config import settings
from bot import telegram_file_archive as archive


@pytest.fixture
def sessions(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'archive.sqlite'}")
    archive.ArchivedTelegramFile.__table__.create(engine)
    crm_db.ApplicationEntity.__table__.create(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    archive.register_capture(factory)
    monkeypatch.setattr(crm_db._engine, "independent_session", factory)
    monkeypatch.setattr(settings, "ufs_enabled", True)
    monkeypatch.setattr(settings, "bot_token", "123:test")
    yield factory
    engine.dispose()


def test_capture_commits_and_rolls_back_with_application(sessions):
    with sessions() as db, db.begin():
        db.add(crm_db.ApplicationEntity(id="app", customer_telegram_id=1, status="draft",
            body={"draft_attachments": [{"file_id": "tg-one", "name": "one.pdf"}]},
            updated_at=datetime.now(timezone.utc)))
    with sessions() as db:
        assert db.scalar(select(archive.ArchivedTelegramFile)).file_id == "tg-one"
        row = db.get(crm_db.ApplicationEntity, "app")
        row.body = {"files": [{"file_id": "tg-two"}]}
        db.flush()
        db.rollback()
    with sessions() as db:
        assert len(db.scalars(select(archive.ArchivedTelegramFile)).all()) == 1


def test_duplicate_refs_and_ufs_are_not_queued(sessions):
    with sessions() as db, db.begin():
        payload = [{"file_id": "tg-one"}, {"file_id": "tg-one"}, {"file_id": "ufs:version"}]
        archive.enqueue(db, payload)
        archive.enqueue(db, payload)
    with sessions() as db:
        assert len(db.scalars(select(archive.ArchivedTelegramFile)).all()) == 1


def test_expired_lease_is_fenced(sessions):
    with sessions() as db, db.begin():
        archive.enqueue(db, {"file_id": "tg-one"})
    old = archive.claim()
    assert archive.claim() is None
    with sessions() as db, db.begin():
        db.get(archive.ArchivedTelegramFile, old["id"]).available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    new = archive.claim()
    archive.finish(old, version_id="stale")
    with sessions() as db:
        assert db.get(archive.ArchivedTelegramFile, old["id"]).version_id is None
    archive.finish(new, version_id="current")
    with sessions() as db:
        assert db.get(archive.ArchivedTelegramFile, old["id"]).version_id == "current"


def test_failures_stay_pending(sessions):
    with sessions() as db, db.begin():
        archive.enqueue(db, {"file_id": "tg-one"})
    job = archive.claim()
    archive.finish(job, error="TimeoutError")
    with sessions() as db:
        row = db.get(archive.ArchivedTelegramFile, job["id"])
        assert row.status == "pending"
        assert row.last_error == "TimeoutError"
        assert row.version_id is None


def test_download_uses_verified_archive_without_telegram(monkeypatch):
    from bot import webapp_files, file_service_client
    monkeypatch.setattr(archive, "archived_reference", lambda file_id: ("version", "scope", "file.pdf"))
    monkeypatch.setattr(file_service_client, "fetch_original", lambda *args: (b"saved", "application/pdf"))
    bot = Mock(get_file=AsyncMock(side_effect=AssertionError("Unexpected Telegram call")))
    assert asyncio.run(webapp_files.download_telegram_file(bot, "tg-one")) == (b"saved", "application/pdf", "file.pdf")
    bot.get_file.assert_not_awaited()


def test_status_reports_unprotected_files(sessions):
    with sessions() as db, db.begin():
        archive.enqueue(db, [{"file_id": "tg-one"}, {"file_id": "tg-two"}])
    job = archive.claim()
    archive.finish(job, error="TimeoutError")
    assert archive.archive_status() == {"ready": 0, "pending": 2, "processing": 0, "retrying": 1}
