#!/usr/bin/env python3
"""Очередь личных уведомлений менеджерам: получатели, retry, persistence."""

from __future__ import annotations

import asyncio
import json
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
    queue_manager_event,
)
from bot.payment_receipt_delivery import (  # noqa: E402
    send_payment_receipt_to_managers,
)


class FakeBot:
    """Записывает успешные отправки и умеет падать для выбранных чатов."""

    def __init__(self, *, fail: bool = False, fail_for=()) -> None:
        self.fail = fail
        self.fail_for = set(fail_for)
        self.messages: list[tuple[int, str, dict]] = []
        self.documents: list[tuple[int, str, dict]] = []
        self.photos: list[tuple[int, str, dict]] = []
        self.attempts: list[tuple[str, int]] = []

    def _failed(self, chat_id: int) -> bool:
        return self.fail or chat_id in self.fail_for

    async def send_message(self, chat_id: int, text: str, **kwargs):
        self.attempts.append(("message", chat_id))
        if self._failed(chat_id):
            raise RuntimeError("temporary failure")
        self.messages.append((chat_id, text, kwargs))
        return SimpleNamespace(message_id=len(self.messages))

    async def send_document(self, chat_id: int, document: str, **kwargs):
        self.attempts.append(("document", chat_id))
        if self._failed(chat_id):
            raise RuntimeError("temporary failure")
        self.documents.append((chat_id, document, kwargs))
        return SimpleNamespace(message_id=len(self.documents))

    async def send_photo(self, chat_id: int, photo: str, **kwargs):
        self.attempts.append(("photo", chat_id))
        if self._failed(chat_id):
            raise RuntimeError("temporary failure")
        self.photos.append((chat_id, photo, kwargs))
        return SimpleNamespace(message_id=len(self.photos))


def submitted_app(st, customer_id: int, topic: str):
    app = st.create_application(customer_id)
    app.work_type_code = "coursework"
    app.work_type_name = "Курсовая"
    app.topic = topic
    app.description = "Описание"
    assert st.submit_application(app.id)
    return app


def use_store(st) -> None:
    storage.store = st
    customer_messaging.store = st
    application_attachments.store = st


def chats(rows) -> list[int]:
    return [row[0] for row in rows]


async def main() -> None:
    logging.disable(logging.CRITICAL)
    settings_before = {
        "manager_telegram_ids": settings.manager_telegram_ids,
        "developer_telegram_ids": settings.developer_telegram_ids,
        "bot_token": settings.bot_token,
        "webapp_public_url": settings.webapp_public_url,
        "crm_use_pg_store": settings.crm_use_pg_store,
        "crm_store_primary": settings.crm_store_primary,
        "crm_normalized_store": settings.crm_normalized_store,
        "crm_staff_from_db": settings.crm_staff_from_db,
    }
    data_before = (storage.DATA_DIR, storage.DATA_FILE, storage.store)
    messaging_store_before = customer_messaging.store
    attachments_store_before = application_attachments.store

    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        settings.manager_telegram_ids = "2,4"
        settings.developer_telegram_ids = ""
        settings.bot_token = ""
        settings.webapp_public_url = ""
        settings.crm_use_pg_store = False
        settings.crm_store_primary = False
        settings.crm_normalized_store = False
        settings.crm_staff_from_db = False

        st = storage.MemoryStore()
        use_store(st)
        try:
            from bot.handlers.customer import (
                _notify_managers_application_edited,
                _notify_managers_new_application,
            )

            # Новая свободная заявка — всем действующим менеджерам.
            free = submitted_app(st, 1, "Свободная заявка")
            bot = FakeBot()
            await _notify_managers_new_application(bot, free)
            assert chats(bot.messages) == [2, 4]
            assert not st.manager_notifications

            # Одинаковый key не создаёт дубль и не отправляется дважды.
            duplicate = submitted_app(st, 1, "Дедупликация")
            queue_manager_event(duplicate, key="duplicate", text="Первый")
            queue_manager_event(duplicate, key="duplicate", text="Второй")
            assert len(st.manager_notifications) == 1
            assert st.manager_notifications[0]["text"] == "Первый"
            bot = FakeBot()
            await flush_manager_events(bot, application_id=duplicate.id)
            assert chats(bot.messages) == [2, 4]
            assert not st.manager_notifications

            # Если заявку забрал менеджер, неотправленное событие идёт только ему.
            queued_free = submitted_app(st, 1, "Забрали до повтора")
            queue_manager_event(queued_free, key="queued-free", text="Событие")
            assert st.claim_application(queued_free.id, 2)[0]
            bot = FakeBot()
            await flush_manager_events(bot, application_id=queued_free.id)
            assert chats(bot.messages) == [2]
            assert not st.manager_notifications

            # Изменение заявки клиентом также уходит только ответственному.
            edit_app = submitted_app(st, 1, "Правка")
            assert st.claim_application(edit_app.id, 2)[0]

            bot = FakeBot()
            await _notify_managers_application_edited(
                bot, edit_app, "Клиент изменил описание"
            )
            assert chats(bot.messages) == [2]
            assert "изменил описание" in bot.messages[0][1]
            assert not st.manager_notifications

            # Все вложения уходят менеджерам; каждое — с кнопкой открытия.
            files_app = submitted_app(st, 1, "Файлы")
            files_app.draft_attachments = [
                {"file_id": "file-1", "kind": "file", "name": "task.pdf"},
                {"file_id": "file-2", "kind": "file", "name": "method.pdf"},
            ]
            st.save()
            bot = FakeBot()
            await application_attachments.commit_and_forward_draft_files(
                bot, files_app
            )
            assert [(row[0], row[1]) for row in bot.documents] == [
                (2, "file-1"),
                (4, "file-1"),
                (2, "file-2"),
                (4, "file-2"),
            ]
            assert all(row[2].get("reply_markup") for row in bot.documents)
            assert not st.manager_notifications

            # UFS-вложение: подписанная ссылка вместо raw Telegram file_id.
            ufs_app = submitted_app(st, 1, "UFS-файл")
            ufs_app.draft_attachments = [
                {"file_id": "ufs:v1", "kind": "file", "name": "task.pdf"}
            ]
            st.save()
            settings.bot_token = "test-secret"
            settings.webapp_public_url = "https://crm.example.test"
            ufs_bot = FakeBot()
            await application_attachments.commit_and_forward_draft_files(
                ufs_bot, ufs_app
            )
            assert not ufs_bot.documents
            assert chats(ufs_bot.messages) == [2, 4]
            assert all(
                "/content" in text and "download=1" in text and "dl=" in text
                for _, text, _ in ufs_bot.messages
            )
            assert not st.manager_notifications
            settings.bot_token = ""
            settings.webapp_public_url = ""

            # Чек из нескольких файлов — только ответственному; клавиатура
            # проверки оплаты на каждом файле.
            receipt_app = submitted_app(st, 1, "Чек")
            assert st.claim_application(receipt_app.id, 2)[0]
            bot = FakeBot()
            await send_payment_receipt_to_managers(
                bot,
                receipt_app,
                {
                    "files": [
                        {
                            "file_id": "receipt-1",
                            "kind": "file",
                            "name": "receipt-1.pdf",
                        },
                        {
                            "file_id": "receipt-2",
                            "kind": "photo",
                            "name": "receipt-2.jpg",
                        },
                    ]
                },
            )
            assert chats(bot.documents) == [2]
            assert chats(bot.photos) == [2]
            assert bot.documents[0][2].get("caption")
            assert bot.documents[0][2].get("reply_markup")
            assert bot.photos[0][2].get("reply_markup")
            assert not st.manager_notifications

            # Частичный сбой: успешному менеджеру не дублируем, после
            # переназначения событие получает новый ответственный.
            partial = submitted_app(st, 1, "Частичный сбой")
            failing = FakeBot(fail_for={4})
            ok, _ = await customer_messaging.deliver_customer_message(
                failing,
                user_id=1,
                role="customer",
                application_id=partial.id,
                text="Важное сообщение",
            )
            assert ok
            assert chats(failing.messages) == [2]
            assert len(st.manager_notifications) == 1
            assert st.manager_notifications[0]["sent_to"] == [2]
            assert st.claim_application(partial.id, 4)[0]
            retry = FakeBot()
            await flush_manager_events(retry, application_id=partial.id)
            assert chats(retry.messages) == [4]
            assert chats(retry.messages).count(2) == 0
            assert not st.manager_notifications

            # Завершённая заявка: очередь очищается без отправки.
            terminal = submitted_app(st, 1, "Завершённая")
            queue_manager_event(terminal, key="terminal", text="Не отправлять")
            updated, error = st.terminalize_application(
                terminal.id, status="cancelled"
            )
            assert updated and not error
            bot = FakeBot()
            await flush_manager_events(bot, application_id=terminal.id)
            assert not bot.messages and not st.manager_notifications

            # Удалённая заявка: устаревшее событие не блокирует очередь.
            removed = submitted_app(st, 1, "Удалённая")
            queue_manager_event(removed, key="removed", text="Не отправлять")
            del st.applications[removed.id]
            bot = FakeBot()
            await flush_manager_events(bot, application_id=removed.id)
            assert not bot.messages and not st.manager_notifications

            # Очередь сохраняется в store.json и переживает перезапуск.
            persisted = submitted_app(st, 1, "Перезапуск")
            queue_manager_event(persisted, key="persisted", text="После рестарта")
            assert len(st.manager_notifications) == 1
            reloaded = storage.MemoryStore()
            assert [row["key"] for row in reloaded.manager_notifications] == [
                "persisted"
            ]
            use_store(reloaded)
            bot = FakeBot()
            await flush_manager_events(bot, application_id=persisted.id)
            assert chats(bot.messages) == [2, 4]
            assert not reloaded.manager_notifications
            use_store(st)

            # Нормализованное PostgreSQL-хранилище обязано зеркалировать очередь.
            from bot.crm_entities import AUX_KEYS

            assert "manager_notifications" in AUX_KEYS
            assert "manager_inbox" in AUX_KEYS

            # Старый store.json с forum_* полями читается, лишние ключи
            # отбрасываются и не попадают в новый снимок состояния.
            legacy_file = Path(directory) / "legacy-store.json"
            legacy_file.write_text(
                json.dumps(
                    {
                        "applications": [
                            {
                                "id": "legacy-app",
                                "customer_telegram_id": 1,
                                "status": "awaiting_price",
                                "topic": "Старая заявка",
                                "forum_chat_id": -100123,
                                "forum_thread_id": 999,
                                "forum_topic_closed": True,
                                "forum_inbox_message_id": 10,
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            current_file = storage.DATA_FILE
            storage.DATA_FILE = legacy_file
            legacy = storage.MemoryStore()
            legacy.save()
            storage.DATA_FILE = current_file
            legacy_app = legacy.applications["legacy-app"]
            assert legacy_app.topic == "Старая заявка"
            assert not any(
                key.startswith("forum") for key in legacy_app.__dataclass_fields__
            )
            assert not any("forum" in key.lower() for key in legacy_app.__dict__)
            assert "forum" not in legacy_file.read_text(encoding="utf-8").lower()
        finally:
            for key, value in settings_before.items():
                setattr(settings, key, value)
            storage.DATA_DIR, storage.DATA_FILE, storage.store = data_before
            customer_messaging.store = messaging_store_before
            application_attachments.store = attachments_store_before

    print("OK: manager notification queue, retry and persistence")


if __name__ == "__main__":
    asyncio.run(main())

