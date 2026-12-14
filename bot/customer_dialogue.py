"""Переписка заказчика по одной заявке: карточка + постраничная история."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.customer_payment_webapp import customer_payment_webapp_button
from bot.customer_screen_kind import (  # noqa: F401 - re-exported for Telegram handlers
    message_is_customer_application_card,
    message_is_customer_chat_panel,
)
from bot.application_status import application_status_key, application_status_label
from bot.formatting import escape_html, short_time, status_next_step
from bot.storage import store

MESSAGES_PER_PAGE = 3
MAX_CHARS_PER_MESSAGE = 420
TELEGRAM_SAFE = 3600
CLIENT_MESSAGE_SOFT_LIMIT = 3500


def _who_label(row: dict) -> str:
    if row.get("who") == "client":
        return "Вы"
    if row.get("label") == "цена":
        return "Менеджер · цена"
    return "Менеджер"


def _format_message_body(row: dict) -> str:
    raw = (row.get("text") or "").replace("📎", "").strip()
    kind = row.get("content_kind", "text")
    is_file = kind in ("file", "photo") or raw.startswith("📎")
    if is_file:
        tail = raw
        if not raw.lower().startswith("прикреплен"):
            raw = f"Прикреплен файл {tail}"
    if len(raw) > MAX_CHARS_PER_MESSAGE:
        return (
            f"{escape_html(raw[:MAX_CHARS_PER_MESSAGE])}…\n"
            f"<i>— показано начало, всего {len(raw)} симв. "
            f"Большие тексты лучше отправлять файлом.</i>"
        )
    return escape_html(raw)


def _reply_quote_html(row: dict) -> str:
    ref = row.get("reply_to")
    if not ref:
        return ""
    who = "Вы" if ref.get("who") == "client" else "Менеджер"
    raw = (ref.get("text") or "").replace("📎", "").strip()
    if not raw and ref.get("file_id"):
        raw = "Вложение"
    if len(raw) > 140:
        raw = raw[:137] + "…"
    return (
        f"<blockquote>"
        f"<b>↩️ {escape_html(who)}</b>\n{escape_html(raw)}"
        f"</blockquote>\n"
    )


def _format_message_block(
    row: dict,
    *,
    newest_on_screen: bool = False,
    quote_preview: bool = False,
) -> str:
    ts = short_time(row.get("at", ""))
    who = _who_label(row)
    body = _format_message_body(row)
    time_bit = f" · <i>{ts}</i>" if ts else ""
    head = f"<b>{who}</b>{time_bit}"
    quote = _reply_quote_html(row)
    if newest_on_screen and row.get("who") == "manager":
        return (
            "<blockquote>"
            f"<b>Новое сообщение</b>\n{quote}{head}\n{body}"
            "</blockquote>"
        )
    if quote_preview:
        return f"<blockquote>{quote}{head}\n{body}</blockquote>"
    return f"{quote}{head}\n{body}"


def conversation_stats(application_id: str) -> tuple[int, dict | None]:
    rows = store.conversation_for_application(application_id, limit=None)
    if not rows:
        return 0, None
    return len(rows), rows[-1]


HISTORY_HINT = (
    "<i>Кнопка «Переписка» — листать по 3 сообщения, сначала свежие.</i>"
)


def customer_thread_summary(application_id: str) -> str:
    """Краткая строка для компактных экранов (диалог без повтора блока)."""
    total, last = conversation_stats(application_id)
    if not total:
        return "💬 Переписки пока нет — нажмите «Написать»."
    who = _who_label(last) if last else "—"
    raw = (last.get("text") or "").replace("📎", "").replace("\n", " ") if last else ""
    tail = escape_html(raw[:70])
    if len(raw) > 70:
        tail += "…"
    return (
        f"Сообщений: <b>{total}</b>\n"
        f"Последнее — <b>{who}</b>: <i>{tail}</i>\n"
        f"{HISTORY_HINT}"
    )


def customer_card_thread_block(
    application_id: str,
    *,
    preview_new_from_manager: bool = False,
) -> str:
    total, last = conversation_stats(application_id)
    if not total:
        return "💬 Переписки пока нет — нажмите «Написать»."
    if preview_new_from_manager:
        last_mgr = _latest_manager_row(application_id)
        if last_mgr:
            return (
                f"Сообщений: <b>{total}</b>\n"
                f"<i>Ниже — последнее от менеджера.</i>\n"
                f"{_format_message_block(last_mgr, quote_preview=True)}\n"
                f"{HISTORY_HINT}"
            )
    if not last:
        return customer_thread_summary(application_id)
    return (
        f"Сообщений: <b>{total}</b>\n"
        f"<i>Ниже — последнее в переписке.</i>\n"
        f"{_format_message_block(last, quote_preview=True)}\n"
        f"{HISTORY_HINT}"
    )


def customer_chat_thread_block(
    application_id: str, *, preview_manager: bool = False
) -> str:
    total, last = conversation_stats(application_id)
    if not total:
        return "💬 Переписки пока нет — напишите менеджеру ниже."
    if not preview_manager:
        return customer_thread_summary(application_id)
    last_mgr = _latest_manager_row(application_id)
    if last_mgr:
        return (
            f"Сообщений: <b>{total}</b>\n"
            f"<i>Ниже — последнее от менеджера.</i>\n"
            f"{_format_message_block(last_mgr, newest_on_screen=True)}\n"
            f"{HISTORY_HINT}"
        )
    if last:
        return (
            f"Сообщений: <b>{total}</b>\n"
            f"<i>Ниже — последнее в переписке.</i>\n"
            f"{_format_message_block(last, quote_preview=True)}\n"
            f"{HISTORY_HINT}"
        )
    return customer_thread_summary(application_id)


def _latest_manager_row(application_id: str) -> dict | None:
    rows = store.conversation_for_application(application_id, limit=None)
    for r in reversed(rows):
        if r.get("who") == "manager":
            return r
    return None


def customer_application_screen(
    application_id: str,
    *,
    just_opened: bool = False,
    preview_new_from_manager: bool = False,
    unread_shown: int = 0,
) -> str:
    app = store.applications.get(application_id)
    if not app:
        return "Заявка не найдена."
    unread_line = ""
    if app.customer_unread_manager and not just_opened:
        unread_line = (
            f"Непрочитанных от менеджера: <b>{app.customer_unread_manager}</b>\n"
        )
    if preview_new_from_manager and just_opened and unread_shown > 0:
        unread_line = (
            f"Ещё непрочитанных от менеджера: "
            f"<b>{unread_shown}</b>\n"
        )
    hint = ""
    if just_opened and not preview_new_from_manager:
        hint = (
            "<i>Карточка заявки — переписка отдельно, не в общем чате.</i>\n\n"
        )
    st_key = application_status_key(app)
    next_step = status_next_step(st_key)
    shown_status = application_status_label(app)
    order = store.order_for_application(app.id)
    if order and order.status == "delivered":
        if any(d.get("status") == "open" for d in order.disputes):
            shown_status = "работа готова · открыт спор"
            next_step = "Менеджер рассматривает спор. Приёмка станет доступна после его закрытия."
        else:
            shown_status = "работа готова · требуется ваша проверка"
            next_step = "Откройте файлы работы и проверьте результат; затем примите работу или отправьте на доработку."
    summary = customer_card_thread_block(
        application_id,
        preview_new_from_manager=preview_new_from_manager and just_opened,
    )
    stage_line = ""
    if app.payment_stages:
        stage = app.payment_stages[app.current_stage]
        stage_line = f"Часть {app.current_stage + 1} из {len(app.payment_stages)}: {escape_html(stage['description'])} · {stage['amount_rub']} ₽\n"
    return (
        f"<b>Работа {escape_html(str(app.customer_number or app.id[:8]))}</b> · {escape_html(app.work_type_name or 'черновик')}\n"
        f"{escape_html(app.topic[:90])}\n"
        f"Статус: <b>{shown_status}</b>\n"
        f"{stage_line}"
        f"<i>{escape_html(next_step)}</i>\n"
        f"{unread_line}"
        f"{hint}"
        f"{summary}"
    )


def _slice_newest_first(
    rows: list[dict], page: int, per_page: int
) -> tuple[list[dict], int, int]:
    total = len(rows)
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(page, pages - 1))
    end = total - page * per_page
    start = max(0, end - per_page)
    return rows[start:end], page, pages


def history_page_text(
    application_id: str,
    page: int,
    *,
    per_page: int | None = None,
) -> tuple[str, int, int]:
    rows = store.conversation_for_application(application_id, limit=None)
    total = len(rows)
    if not total:
        return "<i>Переписки пока нет.</i>", 0, 1
    per_page = per_page or MESSAGES_PER_PAGE
    chunk, page, pages = _slice_newest_first(rows, page, per_page)
    app = store.applications.get(application_id)
    tag = escape_html(str(app.customer_number or application_id[:8])) if app else application_id[:8]
    header = (
        f"<b>Переписка</b> · <code>{tag}</code>\n"
        f"{escape_html((app.work_type_name if app else '')[:40])}\n"
        f"Лист <b>{page + 1}</b>/{pages} · всего {total} сообщ. · <i>сначала новые</i>\n"
        f"<code>━━━━━━━━━━━━</code>\n\n"
    )
    while per_page >= 1:
        blocks: list[str] = []
        for i, r in enumerate(chunk):
            is_newest = page == 0 and i == len(chunk) - 1
            blocks.append(_format_message_block(r, newest_on_screen=is_newest))
        body = "\n\n".join(blocks)
        text = header + body
        if len(text) <= TELEGRAM_SAFE or per_page == 1:
            return text, page, pages
        per_page -= 1
        chunk, page, pages = _slice_newest_first(rows, page, per_page)
    body = (
        _format_message_block(chunk[0], newest_on_screen=page == 0)
        if chunk
        else ""
    )
    return header + body, page, pages


def customer_chat_panel_kb(application_id: str) -> InlineKeyboardMarkup:
    """В режиме «Диалог» — переписка и выход в карточку."""
    p = application_id[:8]
    total, _ = conversation_stats(application_id)
    label = f"Переписка ({total})" if total else "Переписка"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f"cust:hist:{p}:0")],
            [
                InlineKeyboardButton(
                    text="← К заявке", callback_data=f"cust:open:{p}"
                ),
                InlineKeyboardButton(
                    text="🏁 Выйти", callback_data=f"cust:chat:exit:{p}"
                ),
            ],
        ]
    )


def customer_history_kb(application_id: str, page: int, pages: int) -> InlineKeyboardMarkup:
    p = application_id[:8]
    nav: list[InlineKeyboardButton] = []
    if page < pages - 1:
        nav.append(
            InlineKeyboardButton(
                text="◀️ Раньше",
                callback_data=f"cust:hist:{p}:{page + 1}",
            )
        )
    if page > 0:
        nav.append(
            InlineKeyboardButton(
                text="Позже ▶️",
                callback_data=f"cust:hist:{p}:{page - 1}",
            )
        )
    rows: list[list[InlineKeyboardButton]] = []
    if nav:
        rows.append(nav)
    history = store.conversation_for_application(application_id, limit=None)
    chunk, _, _ = _slice_newest_first(history, page, MESSAGES_PER_PAGE)
    for item in chunk:
        if item.get("file_id") and item.get("msg_id"):
            name = (item.get("text") or "Вложение").replace("📎", "").replace("Прикреплен файл", "").strip()
            rows.append([InlineKeyboardButton(text=f"Открыть · {name[:40]}", callback_data=f"cust:file:{p}:{item['msg_id']}")])
    rows.append(
        [
            InlineKeyboardButton(text="Написать менеджеру", callback_data=f"cust:chat:{p}"),
            InlineKeyboardButton(text="← К заявке", callback_data=f"cust:open:{p}"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def customer_order_screen(order_id: str) -> str:
    order = store.orders.get(order_id)
    if not order:
        found = store.find_order_by_id_prefix(order_id[:8])
        order = found
    if not order:
        return "Заказ не найден."
    from bot.formatting import escape_html, order_status_label

    app = store.applications.get(order.application_id)
    hint = {
        "awaiting_stage_payment": "Оплатите следующую часть и приложите чек в карточке заявки.",
        "awaiting_executor": "Менеджер запускает работу по заказу.",
        "in_progress": "Заказ выполняется.",
        "quality_review": "Работа на проверке у менеджера.",
        "reassignment_pending": "Менеджер решает вопрос с исполнителем.",
        "delivered": "Работа готова. Проверьте файлы и примите работу или отправьте на доработку.",
        "payout_pending": "Работа принята, завершаем расчёт с исполнителем.",
        "closed": "Заказ выполнен и закрыт.",
        "cancelled": "Заказ отменён.",
    }.get(order.status, "")
    app_line = ""
    if app:
        app_line = f"Заявка <code>{order.application_id[:8]}</code>\n"
        if app.payment_stages:
            stage = app.payment_stages[app.current_stage]
            app_line += f"Часть {app.current_stage + 1} из {len(app.payment_stages)}: {escape_html(stage['description'])}\n"
    last_dispute = order.disputes[-1] if order.disputes else None
    dispute_line = ""
    if last_dispute:
        dispute_line = ("\n⚠️ Спор открыт и рассматривается." if last_dispute.get("status") == "open" else "\n✅ Спор рассмотрен: " + escape_html((last_dispute.get("decision") or "")[:500]))
    return (
        f"📦 <b>Заказ {order.id[:8]}</b> · {escape_html(order.work_type_name or '—')}\n"
        f"{escape_html((order.topic or '')[:90])}\n"
        f"{app_line}"
        f"Статус: <b>{order_status_label(order.status)}</b>\n"
        f"<i>{escape_html(hint)}</i>{dispute_line}"
    )


def customer_order_kb(order_id: str) -> InlineKeyboardMarkup:
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    order = store.orders.get(order_id) or store.find_order_by_id_prefix(order_id[:8])
    if not order:
        return InlineKeyboardMarkup(inline_keyboard=[])
    p_app = order.application_id[:8]
    p_ord = order.id[:8]
    total, _ = conversation_stats(order.application_id)
    hist_label = f"Переписка ({total})" if total else "Переписка"
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=hist_label, callback_data=f"cust:hist:{p_app}:0")],
    ]
    if order.status not in store._TERMINAL_ORDER_STATUSES:
        rows.insert(0, [InlineKeyboardButton(text="🟠 Спор открыт" if any(d.get("status") == "open" for d in order.disputes) else "⚠️ Спор или жалоба", callback_data=f"dispute:open:{p_ord}")])
    if order.status == "delivered" and not any(d.get("status") == "open" for d in order.disputes):
        from bot.customer_acceptance import acceptance_keyboard
        rows[0:0] = acceptance_keyboard(order, store).inline_keyboard
    if order.status not in store._TERMINAL_ORDER_STATUSES:
        rows.insert(
            0,
            [
                InlineKeyboardButton(
                    text="Написать менеджеру",
                    callback_data=f"cust:chat:{p_app}",
                )
            ],
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="← Мои заказы", callback_data="cust:olist:active:0"
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="← К заявке", callback_data=f"cust:open:{p_app}"
            ),
        ]
    )
    _ = p_ord
    return InlineKeyboardMarkup(inline_keyboard=rows)


def customer_app_kb(app_id: str) -> InlineKeyboardMarkup:
    p = app_id[:8]
    app = store.applications.get(app_id)
    total, _ = conversation_stats(app_id)
    hist_label = f"Переписка ({total})" if total else "Переписка"
    rows: list[list[InlineKeyboardButton]] = []
    order = store.order_for_application(app_id) if app else None
    if order and order.status == "delivered" and not any(d.get("status") == "open" for d in order.disputes):
        from bot.customer_acceptance import acceptance_keyboard
        rows.extend(acceptance_keyboard(order, store).inline_keyboard)
    if app and app.status == "draft":
        rows.append(
            [
                InlineKeyboardButton(
                    text="✏️ Продолжить оформление",
                    callback_data="app:resume_draft",
                )
            ]
        )
    else:
        rows.extend(
            [
                [
                    InlineKeyboardButton(
                        text="Написать менеджеру", callback_data=f"cust:chat:{p}"
                    )
                ],
                [InlineKeyboardButton(text=hist_label, callback_data=f"cust:hist:{p}:0")],
            ]
        )
    if app and app.status == "awaiting_price":
        rows.append(
            [
                InlineKeyboardButton(
                    text="✏️ Редактировать", callback_data=f"cust:edit:{p}"
                )
            ]
        )
    if (
        app
        and app.status == "awaiting_payment"
        and not store.has_open_payment_verify(app.id)
    ):
        pay_web = customer_payment_webapp_button(app.id)
        if pay_web:
            rows.append([pay_web])
        rows.extend(
                [
                    [
                        InlineKeyboardButton(
                            text="Реквизиты", callback_data=f"cust:pay:req:{p}"
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="Прикрепить чек",
                            callback_data=f"cust:pay:ok:{p}",
                        )
                    ],
                ],
            )
    rows.append(
        [InlineKeyboardButton(text="← Мои заявки", callback_data="cust:list:active:0")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)

