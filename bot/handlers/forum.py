"""Ответы менеджеров в супергруппе (тема = заявка) → клиенту в бот."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from bot.config import settings
from bot.manager_chat import deliver_to_customer
from bot.storage import store
from bot.webapp_auth import is_manager

log = logging.getLogger("forum")

router = Router(name="forum")


def _forum_chat_filter(message: Message) -> bool:
    fid = settings.forum_chat_id()
    return bool(fid and message.chat and message.chat.id == fid)


@router.message(Command("forumping"), F.func(_forum_chat_filter), F.message_thread_id)
async def cmd_forum_ping(message: Message) -> None:
    """Проверка: бот видит сообщения в теме."""
    if message.from_user is None or message.from_user.is_bot:
        return
    thread_id = message.message_thread_id
    app = store.find_by_forum_thread(thread_id)
    tag = app.id[:8] if app else "?"
    await message.reply(
        f"✓ Бот получает сообщения в теме (заявка <code>{tag}</code>, thread {thread_id}).",
        allow_sending_without_reply=True,
    )


@router.message(Command("forumid"))
async def cmd_forum_id(message: Message) -> None:
    """Вызовите в супергруппе менеджеров — получите id для .env."""
    if message.chat.type not in ("supergroup", "group"):
        await message.answer("Команда только в группе менеджеров.")
        return
    await message.answer(
        f"Вставьте в <code>.env</code>:\n\n"
        f"<code>MANAGER_FORUM_CHAT_ID={message.chat.id}</code>\n\n"
        f"Тип: {message.chat.type} · темы: "
        f"{'да' if getattr(message.chat, 'is_forum', False) else 'нет — включите в настройках'}"
    )


@router.message(F.func(_forum_chat_filter), F.message_thread_id)
async def forum_manager_reply(message: Message) -> None:
    if message.from_user is None or message.from_user.is_bot:
        return
    if message.message_thread_id is None:
        return
    thread_id = message.message_thread_id
    app = store.find_by_forum_thread(thread_id)
    if app and app.forum_topic_closed:
        await message.reply(
            "Тема закрыта. Ответы клиенту отсюда не принимаем. "
            "Возобновите тему в Telegram или удалите через бота.",
            allow_sending_without_reply=True,
        )
        return
    if not app:
        log.warning(
            "forum reply: тема %s не привязана к заявке (store.json)",
            thread_id,
        )
        await message.reply(
            "⚠️ Тема не привязана к заявке в боте. "
            "Менеджеру: «Заявки в работе» → 📂 Тема.",
            allow_sending_without_reply=True,
        )
        return
    text = (message.text or message.caption or "").strip()
    if not text or text.startswith("/"):
        return
    log.info(
        "forum inbound thread=%s app=%s from=%s reply_to_bot=%s",
        thread_id,
        app.id[:8],
        message.from_user.id,
        bool(
            message.reply_to_message
            and message.reply_to_message.from_user
            and message.reply_to_message.from_user.is_bot
        ),
    )
    uid = message.from_user.id
    if uid == app.customer_telegram_id and not is_manager(uid):
        await message.reply("Клиенту пишите через бота (роль заказчик), не в теме.")
        return
    if is_manager(uid):
        ok_act, tip = store.manager_may_act_on_application(app.id, uid)
        if not ok_act:
            await message.reply(tip, allow_sending_without_reply=True)
            return
    ok, pushed = await deliver_to_customer(
        message.bot,
        application_id=app.id,
        customer_id=app.customer_telegram_id,
        manager_id=message.from_user.id,
        text=text,
        mirror_forum=False,
    )
    if not ok:
        await message.reply(
            "⚠️ Не удалось доставить клиенту. Бот запущен?",
            allow_sending_without_reply=True,
        )
        return
    if pushed:
        await message.reply("✓ Клиенту в боте", allow_sending_without_reply=True)
    else:
        await message.reply(
            "✓ Записано в переписку. "
            "<i>Уведомление в личку не отправлено (тот же tg, что у заказчика в .env).</i>",
            allow_sending_without_reply=True,
        )


@router.message(F.func(_forum_chat_filter))
async def forum_ignore_other(message: Message) -> None:
    """Сообщения в группе без темы / служебные — не «not handled» в логах."""
    return