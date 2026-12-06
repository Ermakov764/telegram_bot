"""Компактная история исполнителя с доступом к вложениям по заказу."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from bot.formatting import escape_html

PAGE_SIZE = 5


def history_page(order, rows: list[dict], page: int):
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    end = max(0, len(rows) - page * PAGE_SIZE)
    chunk = rows[max(0, end - PAGE_SIZE):end]
    lines = [f"📜 <b>Переписка · заказ {escape_html(order.id[:8])}</b>", f"Страница {page + 1}/{pages} · сообщений: {len(rows)}"]
    by_id = {r.get("id"): r for r in rows}
    for row in chunk:
        sender = {"manager": "Менеджер", "system": "Событие"}.get(row.get("sender"), "Вы")
        text = (row.get("text") or "").strip()
        if len(text) > 400:
            text = text[:397] + "…"
        quote = by_id.get(row.get("reply_to_msg_id"))
        quote_text = (quote.get("text") or "📎 Вложение")[:100] if quote else ""
        name = (row.get("attachment") or {}).get("name") or "Вложение"
        body = ("↪ " + escape_html(quote_text) + "\n" if quote_text else "")
        body += escape_html(text) if text else ""
        if row.get("attachment"):
            body += "\n📎 " + escape_html(name[:100])
        lines.append(f"\n<b>{sender}:</b>\n{body or '—'}")
    if not chunk:
        lines.append("\n<i>Переписки пока нет.</i>")
    nav = []
    if page + 1 < pages:
        nav.append(InlineKeyboardButton(text="◀️ Раньше", callback_data=f"exec:hist:{order.id}:{page + 1}"))
    if page > 0:
        nav.append(InlineKeyboardButton(text="Позже ▶️", callback_data=f"exec:hist:{order.id}:{page - 1}"))
    keyboard = [[InlineKeyboardButton(text=f"📎 {((r.get('attachment') or {}).get('name') or 'Вложение')[:25]}", callback_data=f"exec:file:{r['id']}")] for r in chunk if r.get("attachment") and r.get("id")]
    keyboard += [[InlineKeyboardButton(text="📄 Полное сообщение", callback_data=f"exec:full:{r['id']}")] for r in chunk if len((r.get("text") or "").strip()) > 400 and r.get("id")]
    if nav:
        keyboard.append(nav)
    from bot.storage import store
    navigation = []
    if order.status not in store._TERMINAL_ORDER_STATUSES:
        navigation.append(InlineKeyboardButton(text="💬 Диалог", callback_data=f"exec:chat:{order.id}"))
    navigation.append(InlineKeyboardButton(text="← К заказу", callback_data=f"exec:order:{order.id}"))
    keyboard.append(navigation)
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=keyboard), chunk
