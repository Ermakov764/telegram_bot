#!/usr/bin/env python3
"""Проверка единой политики форума без запросов к Telegram."""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.config import settings  # noqa: E402
from bot.application_attachments import commit_and_forward_draft_files  # noqa: E402
from bot.customer_messaging import deliver_customer_message  # noqa: E402
from bot.forum_topics import (  # noqa: E402
    ensure_application_forum_topic,
    route_client_message_to_forum,
)
from bot.storage import ApplicationDraft, store  # noqa: E402


class FakeBot:
    def __init__(self, *, fail_forum_send: bool = False) -> None:
        self.fail_forum_send = fail_forum_send
        self.created_topics: list[tuple[int, str]] = []
        self.sent: list[tuple[int, str, dict]] = []
        self.documents: list[tuple[int, str, dict]] = []

    async def create_forum_topic(self, *, chat_id: int, name: str):
        self.created_topics.append((chat_id, name))
        return SimpleNamespace(message_thread_id=700 + len(self.created_topics))

    async def send_message(self, chat_id: int, text: str, **kwargs):
        if self.fail_forum_send and chat_id == settings.forum_chat_id():
            raise RuntimeError("forum unavailable")
        self.sent.append((chat_id, text, kwargs))
        return SimpleNamespace(message_id=len(self.sent))

    async def send_document(self, chat_id: int, document: str, **kwargs):
        self.documents.append((chat_id, document, kwargs))
        return SimpleNamespace(message_id=len(self.documents))

    async def send_photo(self, chat_id: int, photo: str, **kwargs):
        raise AssertionError("photo was not expected in this scenario")


async def main() -> None:
    logging.disable(logging.CRITICAL)
    old_forum_id = settings.manager_forum_chat_id
    old_manager_ids = settings.manager_telegram_ids
    old_save = store.save
    store.save = lambda: None  # type: ignore[method-assign]
    settings.manager_forum_chat_id = "-100123"
    settings.manager_telegram_ids = "900"

    app = ApplicationDraft(
        id="forum-policy-main",
        customer_telegram_id=100,
        work_type_name="Практика",
        topic="Тема без файлов",
        description="Описание",
        status="awaiting_price",
    )
    fallback_app = ApplicationDraft(
        id="forum-policy-fallback",
        customer_telegram_id=101,
        work_type_name="Практика",
        topic="Резервная доставка",
        status="awaiting_price",
        forum_chat_id=-100123,
        forum_thread_id=999,
    )
    files_app = ApplicationDraft(
        id="forum-policy-files",
        customer_telegram_id=102,
        work_type_name="Практика",
        topic="Заявка с файлом",
        status="awaiting_price",
        draft_attachments=[
            {
                "file_id": "file-1",
                "kind": "file",
                "name": "task.pdf",
            }
        ],
    )
    store.applications[app.id] = app
    store.applications[fallback_app.id] = fallback_app
    store.applications[files_app.id] = files_app

    try:
        bot = FakeBot()
        assert await ensure_application_forum_topic(bot, app)
        assert len(bot.created_topics) == 1
        assert app.forum_thread_id == 701
        assert len(bot.sent) == 2
        assert all(row[2].get("message_thread_id") == 701 for row in bot.sent)

        assert await ensure_application_forum_topic(bot, app)
        assert len(bot.created_topics) == 1
        assert len(bot.sent) == 2

        assert await route_client_message_to_forum(bot, app, 100, "Вопрос")
        assert len(bot.created_topics) == 1
        assert len(bot.sent) == 3
        assert bot.sent[-1][0] == -100123
        assert "Вопрос" in bot.sent[-1][1]

        assert await ensure_application_forum_topic(bot, files_app)
        await commit_and_forward_draft_files(bot, files_app)
        assert files_app.forum_thread_id == 702
        assert len(bot.created_topics) == 2
        assert len(bot.documents) == 1
        assert bot.documents[0][0] == -100123
        assert bot.documents[0][2].get("message_thread_id") == 702

        fallback_bot = FakeBot(fail_forum_send=True)
        ok, _ = await deliver_customer_message(
            fallback_bot,
            user_id=101,
            role="customer",
            application_id=fallback_app.id,
            text="Форум недоступен",
        )
        assert ok
        assert any(chat_id == 900 for chat_id, _, _ in fallback_bot.sent)
    finally:
        settings.manager_forum_chat_id = old_forum_id
        settings.manager_telegram_ids = old_manager_ids
        store.save = old_save  # type: ignore[method-assign]
        store.applications.pop(app.id, None)
        store.applications.pop(fallback_app.id, None)
        store.applications.pop(files_app.id, None)
        store.manager_inbox = [
            row
            for row in store.manager_inbox
            if row.get("application_id")
            not in {app.id, fallback_app.id, files_app.id}
        ]
        store.work_tasks = {
            task_id: task
            for task_id, task in store.work_tasks.items()
            if task.entity_id not in {app.id, fallback_app.id, files_app.id}
        }

    print("OK: forum policy for no-files, files, messages, and DM fallback")


if __name__ == "__main__":
    asyncio.run(main())
