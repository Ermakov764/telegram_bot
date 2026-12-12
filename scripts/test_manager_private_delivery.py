#!/usr/bin/env python3
"""Проверка личных уведомлений менеджерам после отказа от Forum Topics."""

from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bot.application_attachments as application_attachments  # noqa: E402
import bot.customer_messaging as customer_messaging  # noqa: E402
import bot.storage as storage  # noqa: E402
from bot.config import settings  # noqa: E402
from bot.manager_delivery import (  # noqa: E402
    flush_manager_events,
    manager_recipients_for_application,
)
from bot.payment_receipt_delivery import send_payment_receipt_to_managers  # noqa: E402


class FakeBot:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.messages: list[tuple[int, str, dict]] = []
        self.documents: list[tuple[int, str, dict]] = []
        self.photos: list[tuple[int, str, dict]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs):
        if self.fail:
            raise RuntimeError("temporary failure")
        self.messages.append((chat_id, text, kwargs))
        return SimpleNamespace(message_id=len(self.messages))

    async def send_document(self, chat_id: int, document: str, **kwargs):
        if self.fail:
            raise RuntimeError("temporary failure")
        self.documents.append((chat_id, document, kwargs))
        return SimpleNamespace(message_id=len(self.documents))

    async def send_photo(self, chat_id: int, photo: str, **kwargs):
        if self.fail:
            raise RuntimeError("temporary failure")
        self.photos.append((chat_id, photo, kwargs))
        return SimpleNamespace(message_id=len(self.photos))


def submitted_app(st, customer_id: int, topic: str):
    app = st.create_application(customer_id)
    app.work_type_code = "coursework"
    app.work_type_name = "Курсовая"
    app.topic = topic
    app.description = "Описание"
    st.submit_application(app.id)
    return app


async def main() -> None:
    logging.disable(logging.CRITICAL)
    old_manager_ids = settings.manager_telegram_ids
    old_developer_ids = settings.developer_telegram_ids
    old_bot_token = settings.bot_token
    old_data_dir = storage.DATA_DIR
    old_data_file = storage.DATA_FILE
    old_store = storage.store
    old_messaging_store = customer_messaging.store
    old_attachments_store = application_attachments.store

    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        storage.store = storage.MemoryStore()
        st = storage.store
        customer_messaging.store = st
        application_attachments.store = st
        settings.manager_telegram_ids = "2,4"
        settings.developer_telegram_ids = ""
        settings.bot_token = ""
        app = None
        claimed_app = None
        files_app = None
        try:
            app = submitted_app(st, 1, "Свободная заявка")
            bot = FakeBot()
            ok, _ = await customer_messaging.deliver_customer_message(
                bot,
                user_id=1,
                role="customer",
                application_id=app.id,
                text="Нужна помощь",
            )
            assert ok
            assert [row[0] for row in bot.messages] == [2, 4]
            assert all(row[0] != 1 for row in bot.messages)

            claimed_app = submitted_app(st, 1, "Закреплённая заявка")
            assert st.claim_application(claimed_app.id, 2)[0]
            assert manager_recipients_for_application(claimed_app) == [2]
            bot = FakeBot()
            ok, _ = await customer_messaging.deliver_customer_message(
                bot,
                user_id=1,
                role="customer",
                application_id=claimed_app.id,
                text="Ответ ответственному",
            )
            assert ok
            assert [row[0] for row in bot.messages] == [2]

            files_app = submitted_app(st, 1, "Заявка с файлом")
            files_app.draft_attachments = [
                {"file_id": "file-1", "kind": "file", "name": "task.pdf"}
            ]
            st.save()
            bot = FakeBot()
            await application_attachments.commit_and_forward_draft_files(
                bot, files_app
            )
            assert [row[0] for row in bot.documents] == [2, 4]
            assert all(row[2].get("reply_markup") for row in bot.documents)

            receptions = FakeBot()
            await send_payment_receipt_to_managers(
                receptions,
                claimed_app,
                {
                    "file_id": "receipt-1",
                    "kind": "file",
                    "name": "receipt.pdf",
                    "files": [],
                },
            )
            assert [row[0] for row in receptions.documents] == [2]

            # Временная ошибка: событие остаётся в очереди, а после назначения
            # менеджера повторяется только ответственному.
            retry_app = submitted_app(st, 1, "Очередь уведомлений")
            failed_bot = FakeBot(fail=True)
            ok, _ = await customer_messaging.deliver_customer_message(
                failed_bot,
                user_id=1,
                role="customer",
                application_id=retry_app.id,
                text="Повторить доставку",
            )
            assert ok
            assert len(st.manager_notifications) == 1
            assert not failed_bot.messages
            assert st.claim_application(retry_app.id, 2)[0]
            retry_bot = FakeBot()
            await flush_manager_events(retry_bot, application_id=retry_app.id)
            assert [row[0] for row in retry_bot.messages] == [2]
            assert not st.manager_notifications

            assert not hasattr(st, "find_by_forum_thread")
            assert not hasattr(st, "forum_should_close")
        finally:
            settings.manager_telegram_ids = old_manager_ids
            settings.developer_telegram_ids = old_developer_ids
            settings.bot_token = old_bot_token
            storage.DATA_DIR = old_data_dir
            storage.DATA_FILE = old_data_file
            storage.store = old_store
            customer_messaging.store = old_messaging_store
            application_attachments.store = old_attachments_store

    # Старые forum_* ключи в store.json не мешают загрузке и больше не
    # попадают в модель/новые снимки состояния.
    runtime = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "bot").rglob("*.py")
    ).lower()
    assert "forum" not in runtime
    assert "manager_forum_chat_id" not in runtime
    assert not hasattr(settings, "manager_forum_chat_id")
    assert not (ROOT / "bot" / "forum_topics.py").exists()
    assert not (ROOT / "bot" / "handlers" / "forum.py").exists()
    assert not (ROOT / "scripts" / "test_forum_policy.py").exists()
    print("OK: private manager delivery and no forum runtime dependencies")


if __name__ == "__main__":
    asyncio.run(main())
