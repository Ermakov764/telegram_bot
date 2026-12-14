"""Доставка чека оплаты ответственному менеджеру в личные сообщения."""

from __future__ import annotations

from aiogram import Bot

from bot.formatting import escape_html
from bot.manager_delivery import flush_manager_events, queue_manager_event
from bot.file_service_client import ufs_enabled
from bot.payment_receipt_util import receipt_file_entries
from bot.ufs_file_ref import ufs_version_from_file_id


def _receipt_uses_ufs_only(files: list[dict]) -> bool:
    if not ufs_enabled():
        return False
    return bool(files) and all(
        item.get("ufs_version_id") or ufs_version_from_file_id(str(item.get("file_id") or ""))
        for item in files
    )


async def send_payment_receipt_to_managers(bot: Bot, app, receipt: dict) -> None:
    files = receipt_file_entries(receipt)
    if not files:
        return
    version = app.payment_receipt_version or ""
    if _receipt_uses_ufs_only(files):
        caption = (
            f"<b>Чек оплаты</b> · <code>{app.id[:8]}</code>\n"
            f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:50])}\n"
            f"Клиент tg:<code>{app.customer_telegram_id}</code>\n"
            "<i>Проверьте фактическое поступление денег.</i>"
        )
        if app.payment_stages:
            stage = app.payment_stages[app.current_stage]
            caption += f"\nПлатёж {app.current_stage + 1} из {len(app.payment_stages)}: <b>{stage['amount_rub']} ₽</b>"
        for index, item in enumerate(files):
            queue_manager_event(
                app,
                key=f"receipt-ufs:{app.id}:{version}:{index}:{item.get('file_id')}",
                text=caption if index == 0 else "",
                file_id=str(item.get("file_id") or ""),
                content_kind=str(item.get("kind") or "file"),
                keyboard="payment_review",
                file_name=str(item.get("name") or "чек")[:200],
            )
        await flush_manager_events(bot, application_id=app.id)
        return
    caption = (
        f"<b>Чек оплаты</b> · <code>{app.id[:8]}</code>\n"
        f"{escape_html(app.work_type_name)} — {escape_html(app.topic[:50])}\n"
        f"Клиент tg:<code>{app.customer_telegram_id}</code>\n"
        "<i>Проверьте фактическое поступление денег.</i>"
    )
    if app.payment_stages:
        stage = app.payment_stages[app.current_stage]
        caption += f"\nПлатёж {app.current_stage + 1} из {len(app.payment_stages)}: <b>{stage['amount_rub']} ₽</b>"
    for index, item in enumerate(files):
        queue_manager_event(
            app,
            key=f"receipt:{app.id}:{version}:{index}:{item.get('file_id')}",
            text=caption if index == 0 else "",
            file_id=str(item.get("file_id") or ""),
            content_kind=str(item.get("kind") or "file"),
            keyboard="payment_review",
            file_name=str(item.get("name") or "чек")[:200],
        )
    await flush_manager_events(bot, application_id=app.id)
