"""QueuedBot must forward access context so background notifications are re-checked.

Without ``application_id``/``order_id``/``required_role`` the durable job has
``needs_check == False`` and is delivered to a possibly stale recipient. Business
notifications must carry the context; system messages stay a separate category.
"""
import asyncio

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from bot import crm_db
from bot.crm_core_models import NotificationJob
from bot.crm_transactions import bind_session
from bot.notification_access import job_access_from_columns
from bot.queued_bot import QueuedBot


class ForbiddenBot:
    def __getattr__(self, name):
        raise AssertionError(f"Telegram method {name} was called directly")


@pytest.fixture
def queue(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'queue.db'}")
    crm_db.Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    yield factory
    engine.dispose()


def test_queued_bot_forwards_access_context(queue):
    async def scenario():
        with queue.begin() as db:
            with bind_session(db):
                await QueuedBot(ForbiddenBot()).send_message(
                    7, "Reminder",
                    application_id="app", order_id="order", required_role="manager",
                )

    asyncio.run(scenario())
    with queue() as db:
        job = db.scalar(select(NotificationJob).where(NotificationJob.recipient_id == 7))
        assert job is not None
        assert job.application_id == "app"
        assert job.order_id == "order"
        assert job.required_role == "manager"
        assert job_access_from_columns(job).needs_check is True


def test_queued_bot_document_and_photo_forward_access_context(queue):
    async def scenario():
        with queue.begin() as db:
            with bind_session(db):
                await QueuedBot(ForbiddenBot()).send_document(
                    9, "file-1", caption="Receipt",
                    application_id="app", order_id="order", required_role="manager",
                    sensitive=True,
                )
                await QueuedBot(ForbiddenBot()).send_photo(
                    10, "photo-1", caption="Photo",
                    application_id="app", order_id="order", required_role="executor",
                    assignment_version=3,
                )

    asyncio.run(scenario())
    with queue() as db:
        rows = db.scalars(select(NotificationJob).where(
            NotificationJob.recipient_id.in_([9, 10])
        )).all()
    by_chat = {row.recipient_id: row for row in rows}
    assert by_chat[9].sensitive is True
    assert by_chat[9].required_role == "manager"
    assert by_chat[10].required_role == "executor"
    assert by_chat[10].assignment_version == 3
    assert all(job_access_from_columns(row).needs_check for row in rows)


def test_queued_bot_system_message_has_no_access_check(queue):
    async def scenario():
        with queue.begin() as db:
            with bind_session(db):
                await QueuedBot(ForbiddenBot()).send_message(8, "System menu")

    asyncio.run(scenario())
    with queue() as db:
        job = db.scalar(select(NotificationJob).where(NotificationJob.recipient_id == 8))
        assert job is not None
        assert job_access_from_columns(job).needs_check is False
