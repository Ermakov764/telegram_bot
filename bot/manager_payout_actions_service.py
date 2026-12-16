"""Payout receipt and executor conversation operations."""

from __future__ import annotations
from aiogram import Bot
from aiogram.types import BufferedInputFile
from bot.domain_errors import DomainError

from bot.domain_errors import ErrorCode
from services.crm.modules.orders.service import executor_chat_order

_MAX_MANAGER_UPLOAD = 20 * 1024 * 1024


def _payout_for_manager(store, order_id, manager_id):
    order = executor_chat_order(store, order_id, manager_id)
    payout = next((p for p in store.executor_payouts if p.get("order_id") == order.id), None)
    if not payout:
        raise DomainError(ErrorCode.NOT_FOUND, "Выплата не найдена")
    return order, payout


async def upload_payout_receipt(store, _with_bot, order_id, file, user):
    from uuid import uuid4

    order, payout = _payout_for_manager(store, order_id, user.telegram_id)
    if (
        order.status != "payout_pending"
        or payout.get("status") != "requisites_confirmed"
        or payout.get("amount_kopecks") is None
    ):
        raise DomainError(ErrorCode.CONFLICT, "Нужны подтверждённые реквизиты и сумма")
    version = payout.get("requisites_version")
    raw = await file.read()
    if not raw or len(raw) > _MAX_MANAGER_UPLOAD:
        raise DomainError(ErrorCode.BAD_REQUEST, "Нужен файл размером до 20 МБ")
    filename = (file.filename or "receipt").strip()[:200]

    async def upload(bot: Bot):
        sent = await bot.send_document(
            user.telegram_id,
            BufferedInputFile(raw, filename=filename),
            caption=f"Черновик чека по заказу {order.id[:8]}",
        )
        return sent.document.file_id

    try:
        file_id = await _with_bot(upload)
    except Exception:
        raise DomainError(ErrorCode.DELIVERY_FAILED, "Не удалось сохранить файл в Telegram")
    if (
        order.status != "payout_pending"
        or payout.get("status") != "requisites_confirmed"
        or payout.get("requisites_version") != version
    ):
        raise DomainError(
            ErrorCode.CONFLICT, "Реквизиты изменились; проверьте их и приложите чек заново"
        )
    draft_version = uuid4().hex[:8]
    payout["receipt_draft"] = {
        "receipt": {"kind": "document", "file_id": file_id, "name": filename},
        "version": draft_version,
        "requisites_version": version,
        "manager_id": user.telegram_id,
    }
    store.save()
    return {"version": draft_version, "filename": filename}


async def confirm_executor_payout(store, _with_bot, order_id, body, user):
    order, payout = _payout_for_manager(store, order_id, user.telegram_id)
    draft = payout.get("receipt_draft") or {}
    if (
        not draft
        or draft.get("version") != body.version
        or draft.get("requisites_version") != payout.get("requisites_version")
    ):
        raise DomainError(ErrorCode.CONFLICT, "Черновик устарел, проверьте реквизиты и чек")
    payout["receipt"] = draft["receipt"]
    updated, error = store.complete_executor_payout(order.id, user.telegram_id)
    if not updated:
        payout.pop("receipt", None)
        raise DomainError(ErrorCode.CONFLICT, error or "Выплата недоступна")
    payout.pop("receipt_draft", None)
    store.save()
    try:
        from bot.executor_payout import send_receipt

        async def send(bot: Bot):
            await send_receipt(bot, order, payout)

        await _with_bot(send)
    except Exception:
        pass
    return {"ok": True, "receipt_pending": bool(payout.get("receipt_pending"))}


async def discard_payout_receipt(store, order_id, user):
    order, payout = _payout_for_manager(store, order_id, user.telegram_id)
    if order.status != "payout_pending":
        raise DomainError(ErrorCode.CONFLICT, "Выплата завершена")
    payout.pop("receipt_draft", None)
    store.save()
    return {"ok": True}


async def executor_chat_history(store, order_id, user):
    order = executor_chat_order(store, order_id, user.telegram_id)
    rows = store.executor_conversation(order.id)
    changed = False
    for row in rows:
        if row.get("sender") == "executor" and not row.get("manager_read"):
            row["manager_read"] = True
            changed = True
    if changed:
        store.save()
    return {"messages": rows, "closed": order.status in store._TERMINAL_ORDER_STATUSES}


async def executor_chat_send(store, _with_bot, order_id, body, user):
    order = executor_chat_order(store, order_id, user.telegram_id, sending=True)
    message = body.text.strip()
    if not message or len(message) > 4000:
        raise DomainError(ErrorCode.BAD_REQUEST, "Введите сообщение длиной до 4000 символов")
    reply_id = (
        body.reply_to_msg_id
        if any(r.get("id") == body.reply_to_msg_id for r in store.executor_conversation(order.id))
        else None
    )
    row = store.add_executor_message(
        order.id, "manager", user.telegram_id, message, reply_to_msg_id=reply_id
    )
    from bot.executor_notify import notify_executor_messages

    try:

        async def notify(bot: Bot):
            await notify_executor_messages(bot, order.executor_telegram_id)

        await _with_bot(notify)
    except Exception:
        pass
    return {"delivered": True, "notified": bool(row.get("executor_notified"))}
