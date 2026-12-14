"""Предложения исполнителям и постановка уведомлений в очередь."""

from __future__ import annotations

import logging
import asyncio
from uuid import uuid4

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.config import settings
from bot.formatting import escape_html, order_status_label
from bot.storage import MemoryStore, store, utc_now_iso

log = logging.getLogger(__name__)


def offer_format(order, app, offer: dict) -> str:
    from bot.executor_compensation import compensation_kopecks, format_compensation
    amount = order.executor_payout_kopecks
    if app and app.manager_panel.get("settlement_per_stage"):
        amount = app.payment_stages[app.current_stage]["executor_fee_kopecks"]
    if amount is None:
        amount = compensation_kopecks(app.price_rub if app else None)
    price = f"\nВознаграждение: <b>{format_compensation(amount)}</b>" if amount is not None else "\nВознаграждение: уточните у менеджера"
    desc = (order.description or (app.description if app else "") or "").strip()
    stage_text = ""
    if app and app.payment_stages:
        stage = app.payment_stages[app.current_stage]
        stage_text = f"\n\nТекущая часть {app.current_stage + 1} из {len(app.payment_stages)}: {escape_html(stage['description'])}"
    from bot.application_details import format_application_details
    details = format_application_details(app).strip() if app else ""
    subject = f"\n\n{details}" if details else ""
    if len(desc) > 400:
        desc = desc[:397] + "…"
    parts = (
        f"\nЧастей: {order.parts_count}"
        if order.parts_count and order.parts_count > 1
        else ""
    )
    approved = 0
    if app:
        package = (app.payment_stages[app.current_stage].get("material_package") if app.payment_stages else None) or app.manager_panel.get("package") or {}
        approved = len([row for row in package.get("files", []) if row.get("status") == "accepted"])
        if not approved:
            materials = app.manager_panel.get("materials", {})
            approved = sum(1 for meta in materials.values() if meta.get("status") == "accepted" and meta.get("selected"))
    files = f"\nОдобренные материалы к заданию: <b>{approved}</b> файл(ов)" if approved else ""
    from bot.identifiers import order_display

    return (
        f"📋 <b>Предложение по заказу</b> <code>{order_display(order)}</code>\n"
        f"{escape_html(order.work_type_name)} — {escape_html(order.topic[:80])}\n"
        f"Статус: {escape_html(order_status_label(order.status))}"
        f"{price}{parts}{subject}"
        + (f"\n\n{escape_html(desc)}" if desc else "")
        + stage_text
        + files
        + "\n\n<i>Заказчик недоступен — вопросы только менеджеру.</i>"
    )


def offer_keyboard(offer_id: str) -> InlineKeyboardMarkup:
    short = offer_id[:12]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Принять",
                    callback_data=f"exec:offer:ok:{short}",
                ),
                InlineKeyboardButton(
                    text="❌ Отказ",
                    callback_data=f"exec:offer:no:{short}",
                ),
            ],
        ]
    )


def create_offers_for_order(st: MemoryStore, order_id: str, *, save: bool = True) -> list[dict]:
    """Rank candidates and create a sequential queue; only the best is pending."""
    from bot.matching import activate_next_offer, rank_candidates

    order = st.orders.get(order_id)
    if not order or order.status != "awaiting_executor":
        return []
    if not settings.executor_ids():
        return []
    ranked = rank_candidates(st, order)
    if not ranked:
        return []
    existing = {
        int(row.get("executor_telegram_id") or 0)
        for row in st.executor_offers
        if row.get("order_id") == order_id and row.get("status") not in {"archived", "expired", "rejected"}
    }
    created: list[dict] = []
    now = utc_now_iso()
    for rank, candidate in enumerate(ranked, start=1):
        eid = int(candidate["executor_id"])
        if eid in existing:
            continue
        row = {
            "id": uuid4().hex[:12],
            "order_id": order_id,
            "executor_telegram_id": eid,
            "status": "queued",
            "rank": rank,
            "score": candidate["score"],
            "score_factors": candidate["factors"],
            "complexity": candidate["required_complexity"],
            "created_at": now,
        }
        st.executor_offers.append(row)
        created.append(row)
    if not any(
        row.get("order_id") == order_id and row.get("status") == "pending"
        for row in st.executor_offers
    ):
        activate_next_offer(st, order_id)
    if created and save:
        st.save()
    return created


_offer_notify_lock = None


async def notify_pending_offers(bot: Bot, offers: list[dict]) -> None:
    from bot.crm_transactions import current_session

    if current_session() is not None:
        queue_pending_offers(offers)
        return
    global _offer_notify_lock
    if _offer_notify_lock is None:
        _offer_notify_lock = asyncio.Lock()
    async with _offer_notify_lock:
        await _notify_pending_offers_locked(bot, offers)


def queue_pending_offers(offers):
    from bot.crm_transactions import current_session
    from bot.notification_queue import NotificationJob, cancel_pending, enqueue
    from bot.menu_kb import main_menu_for_user

    db = current_session()
    inactive_ids = ["executor-offer:" + row["id"] for row in store.executor_offers
                    if row.get("status") != "pending"
                    or not store.orders.get(row.get("order_id"))
                    or store.orders[row["order_id"]].status != "awaiting_executor"]
    cancel_pending(db, inactive_ids + [identifier + ":menu" for identifier in inactive_ids])
    for offer in offers:
        identifier = "executor-offer:" + offer["id"]
        job = db.get(NotificationJob, identifier)
        if job is not None:
            if job.status == "delivered" and not offer.get("notified_at"):
                offer["notified_at"] = job.delivered_at.isoformat()
            continue
        order = store.orders.get(offer.get("order_id"))
        if not order or order.status != "awaiting_executor" or offer.get("status") != "pending":
            continue
        eid = int(offer["executor_telegram_id"])
        if (eid in store.executor_paused or eid in order.previous_executor_ids
                or not store.executor_has_capacity(eid)
                or (not settings.allow_self_assignment and eid in {order.customer_telegram_id, order.manager_telegram_id})
                or store.get_role(eid) not in {None, "executor"}):
            continue
        app = store.applications.get(order.application_id)
        enqueue(db, identifier, chat_id=eid,
                text=offer_format(order, app, offer) + "\n\n👇 Решение по предложению:",
                reply_markup=offer_keyboard(offer["id"]),
                application_id=order.application_id, order_id=order.id,
                required_role="executor",
                assignment_version=order.assignment_version)
        from bot.executor_notify import active_executor_sessions
        from bot.webapp_auth import is_executor

        if is_executor(eid) and eid not in active_executor_sessions:
            enqueue(db, identifier + ":menu", chat_id=eid, text="Меню исполнителя",
                    reply_markup=main_menu_for_user(eid), required_role="executor")
    store.save()


async def _notify_pending_offers_locked(bot: Bot, offers: list[dict]) -> None:
    notified_ids: set[int] = set()
    for offer in offers:
        saved = next((o for o in store.executor_offers if o.get("id") == offer.get("id")), None)
        if not saved or saved.get("notified_at") or saved.get("status") != "pending":
            continue
        offer = saved
        order = store.orders.get(offer.get("order_id", ""))
        if not order or order.status != "awaiting_executor" or offer.get("status") != "pending":
            continue
        app = store.applications.get(order.application_id)
        eid = int(offer["executor_telegram_id"])
        if eid in store.executor_paused or eid in order.previous_executor_ids or not store.executor_has_capacity(eid) or (not settings.allow_self_assignment and eid in {order.customer_telegram_id, order.manager_telegram_id}) or store.get_role(eid) not in {None, "executor"}:
            continue
        text = offer_format(order, app, offer)
        try:
            await bot.send_message(
                eid,
                text + "\n\n👇 Решение по предложению:",
                reply_markup=offer_keyboard(offer["id"]),
            )
            saved = next((o for o in store.executor_offers if o.get("id") == offer.get("id")), None)
            if saved is not None:
                saved["notified_at"] = utc_now_iso()
            store.save()
            notified_ids.add(eid)
        except Exception:
            log.exception("notify executor offer %s", offer.get("id"))
    if notified_ids:
        from bot.executor_notify import refresh_executor_menu
        for eid in notified_ids:
            await refresh_executor_menu(bot, eid)


async def sync_executor_offers(bot: Bot, executor_id: int) -> None:
    """Подключить настроенного исполнителя к уже ожидающим заказам."""
    if executor_id not in settings.executor_ids() or store.get_role(executor_id) != "executor":
        return
    for order in list(store.orders.values()):
        if order.status == "awaiting_executor":
            create_offers_for_order(store, order.id)
    pending = [row for row in store.pending_offers_for_executor(executor_id) if not row.get("notified_at")]
    if pending:
        await notify_pending_offers(bot, pending)


async def deliver_materials_to_executor(
    bot: Bot, *, order_id: str, executor_id: int
) -> None:
    order = store.orders.get(order_id)
    if not order:
        return
    app = store.applications.get(order.application_id)
    if not app or not app.draft_attachments:
        await bot.send_message(
            executor_id,
            "Материалов от заказчика в заявке нет — уточните у менеджера.",
        )
        return
    await bot.send_message(
        executor_id,
        f"📎 Материалы по заказу <code>{order_id[:8]}</code> (только для работы):",
    )
    for att in app.draft_attachments:
        fid = att.get("file_id")
        if not fid:
            continue
        name = att.get("name", "файл")
        try:
            if att.get("kind") == "photo":
                await bot.send_photo(executor_id, fid, caption=name[:200])
            else:
                await bot.send_document(executor_id, fid, caption=name[:200])
        except Exception:
            log.exception("send material to executor order=%s", order_id[:8])


def find_offer(offer_id: str) -> dict | None:
    pref = (offer_id or "").strip()
    if not pref:
        return None
    for o in store.executor_offers:
        if o.get("id") == pref or str(o.get("id", "")).startswith(pref):
            return o
    return None
