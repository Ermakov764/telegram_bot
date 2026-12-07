"""Компактные экраны: один блок текста + inline-кнопки."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.formatting import escape_html, short_time, status_label
from bot.forum_topics import forum_enabled, forum_topic_linked, topic_is_open
from bot.storage import ApplicationDraft, store

_PREVIEW_LINES = 5

_BADGE_ICON = {
    "цена": "💰",
    "сообщение": "💬",
    "оплата": "💳",
    "качество": "✓",
    "исполнитель": "👷",
}


def _format_row_line(r: dict) -> str:
    ts = short_time(r.get("at", ""))
    if r.get("who") == "client":
        who = "👤"
    else:
        mid = r.get("manager_telegram_id")
        who = f"👔{mid}" if mid else "👔"
    text = escape_html((r.get("text") or "").replace("\n", " ")[:120])
    time_bit = f"<i>{ts}</i> " if ts else ""
    return f"{who} {time_bit}{text}"


def thread_preview_block(
    application_id: str, *, preview: int = _PREVIEW_LINES
) -> tuple[str, int]:
    rows = store.conversation_for_application(application_id, limit=None)
    total = len(rows)
    if not total:
        return "<i>Диалог пуст.</i>", 0
    tail = rows[-preview:]
    body = "\n".join(_format_row_line(r) for r in tail)
    more = ""
    if total > preview:
        more = f"\n<i>… ещё {total - preview} из {total} — кнопка «История»</i>"
    return f"<code>────</code>\n{body}{more}", total


def _claim_status_line(application_id: str) -> str:
    app = store.applications.get(application_id)
    if not app or app.status in store._TERMINAL_APP_STATUSES:
        return ""
    owner = store.application_claimed_by(application_id)
    if owner is None:
        return "<i>Исполнитель: не назначен — «✋ Взять в работу».</i>\n"
    return f"<i>Исполнитель: менеджер tg:<code>{owner}</code></i>\n"


def application_screen(application_id: str, *, mode: str = "view") -> str:
    app = store.applications.get(application_id)
    if not app:
        return "Заявка не найдена."
    tag = app.id[:8]
    preview, _total = thread_preview_block(application_id)
    header_icon = "💬" if mode == "chat" else "📋"
    mode_line = (
        "<b>Режим чата</b> — пишите в поле ввода.\n"
        if mode == "chat"
        else ""
    )
    receipt_line = ""
    if app.payment_receipt:
        receipt_name = escape_html(app.payment_receipt.get("name", "чек"))
        receipt_line = f"🧾 Чек к оплате: <b>{receipt_name}</b>\n"
    if app.payment_stages:
        stage = app.payment_stages[app.current_stage]
        receipt_line += f"Часть {app.current_stage + 1} из {len(app.payment_stages)} · {stage['amount_rub']} ₽ · {escape_html(stage['description'])}\n"
    return (
        f"{header_icon} <b>{tag}</b> · {escape_html(app.work_type_name)}\n"
        f"{escape_html(app.topic[:90])}\n"
        f"Клиент <code>{app.customer_telegram_id}</code> · "
        f"<b>{status_label(app.status)}</b>\n"
        f"{_claim_status_line(application_id)}"
        f"{receipt_line}"
        f"{mode_line}\n"
        f"{preview}"
    )


def _format_application_line(i: int, it: dict, *, show_owner: bool) -> str:
    tag = it["application_id"][:8]
    badges = it.get("badges") or []
    note = "".join(_BADGE_ICON.get(b, "·") for b in badges)
    if it.get("has_forum_topic"):
        note += "📂"
    exec_bit = ""
    if show_owner:
        owner = it.get("claimed_by")
        exec_bit = f" 👔{owner}" if owner else " <b>своб.</b>"
    topic_or_preview = (
        escape_html((it.get("preview") or "")[:50])
        if it.get("preview")
        else escape_html((it.get("topic") or "")[:40])
    )
    return (
        f"{i}. <code>{tag}</code> {note}{exec_bit} "
        f"{escape_html(it.get('work_type') or '')} — "
        f"<i>{topic_or_preview}</i>"
    )


def new_pool_screen(apps: list[ApplicationDraft]) -> str:
    if not apps:
        return (
            "<b>Новые заявки</b>\n"
            "Пул пуст — ждём отправки от клиентов "
            "(<code>awaiting_price</code>, без исполнителя)."
        )
    lines = [
        "<b>Новые заявки</b> · общий пул (все менеджеры):\n",
        "<i>Только отправленные заявки без «✋ Взять в работу». "
        "Черновики у заказчика в пул не попадают.</i>\n",
    ]
    for i, app in enumerate(apps[:12], start=1):
        tag = app.id[:8]
        lines.append(
            f"{i}. <code>{tag}</code> 🆕 "
            f"{escape_html(app.work_type_name)} — "
            f"<i>{escape_html(app.topic[:50])}</i>\n"
            f"   Клиент <code>{app.customer_telegram_id}</code>"
        )
    lines.append(
        "\n<i>Откройте заявку → «✋ Взять в работу» — она исчезнет отсюда "
        "и появится у вас в «Заявки в работе».</i>"
    )
    return "\n".join(lines)


def in_progress_screen(items: list[dict]) -> str:
    if not items:
        return (
            "<b>Заявки в работе</b>\n"
            "У вас нет закреплённых заявок. "
            "Возьмите новую в «Новые заявки»."
        )
    lines = [
        "<b>Заявки в работе</b> · только ваши закреплённые:\n",
    ]
    for i, it in enumerate(items[:12], start=1):
        status = it.get("status") or ""
        st = status_label(status) if status else ""
        extra = f" · {st}" if st else ""
        lines.append(_format_application_line(i, it, show_owner=False) + extra)
    lines.append(
        "\n<i>Иконки: 💰 цена · 💬 сообщение · 💳 оплата. "
        "Сообщения клиента — только здесь, не в общем пуле.</i>"
    )
    return "\n".join(lines)


def queue_screen(items: list[dict]) -> str:
    """Legacy / внутренний просмотр work_tasks."""
    if not items:
        return "Очередь пуста."
    lines = ["<b>Очередь</b> (work_tasks):\n"]
    for i, it in enumerate(items[:12], start=1):
        if it.get("kind") == "orphan_message":
            lines.append(
                f"{i}. ⚠️ без заявки · tg:{it.get('customer_telegram_id')} — "
                f"<i>{escape_html((it.get('preview') or '')[:50])}</i>"
            )
            continue
        lines.append(_format_application_line(i, it, show_owner=True))
    return "\n".join(lines)


def new_pool_keyboard(apps: list[ApplicationDraft]) -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for app in apps[:12]:
        p = app.id[:8]
        row.append(
            InlineKeyboardButton(text=f"🆕 {p}", callback_data=f"mgr:open:{p}")
        )
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append(
        [InlineKeyboardButton(text="Обновить", callback_data="mgr:newpool")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def in_progress_keyboard(items: list[dict]) -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for it in items[:12]:
        p = it["application_id"][:8]
        badges = it.get("badges") or []
        note = "".join(_BADGE_ICON.get(b, "") for b in badges)[:3]
        row.append(
            InlineKeyboardButton(text=f"{p}{note}", callback_data=f"mgr:open:{p}")
        )
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append(
        [InlineKeyboardButton(text="Обновить", callback_data="mgr:mywork")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def queue_keyboard(items: list[dict]) -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for it in items[:12]:
        if it.get("kind") == "orphan_message":
            cid = it.get("customer_telegram_id")
            label = f"⚠️ {cid}"
            data = f"mgr:replyc:{cid}"
        else:
            p = it["application_id"][:8]
            badges = it.get("badges") or []
            note = "".join(_BADGE_ICON.get(b, "") for b in badges)[:3]
            label = f"{p}{note}"
            data = f"mgr:open:{p}"
        row.append(InlineKeyboardButton(text=label[:64], callback_data=data))
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append(
        [InlineKeyboardButton(text="Обновить", callback_data="mgr:newpool")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def manager_app_kb(
    app_id: str, *, in_chat: bool, manager_id: int | None = None
) -> InlineKeyboardMarkup:
    p = app_id[:8]
    app = store.applications.get(app_id)
    owner = store.application_claimed_by(app_id) if app else None
    rows: list[list[InlineKeyboardButton]] = []
    if app and app.status not in store._TERMINAL_APP_STATUSES:
        if owner is None:
            rows.append(
                [
                    InlineKeyboardButton(
                        text="✋ Взять в работу",
                        callback_data=f"mgr:claim:{p}",
                    )
                ]
            )
        elif manager_id is not None and owner == manager_id:
            rows.append(
                [
                    InlineKeyboardButton(
                        text="✓ Вы ведёте заявку",
                        callback_data=f"mgr:claim:{p}",
                    )
                ]
            )
        else:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"🔒 Занято tg:{owner}",
                        callback_data=f"mgr:busy:{p}",
                    )
                ]
            )
    if (
        app
        and app.status == "awaiting_payment"
        and manager_id is not None
        and store.has_open_payment_verify(app_id)
        and owner == manager_id
    ):
        rows.extend(
            [
                [
                    InlineKeyboardButton(
                        text="✅ Оплата подтверждена",
                        callback_data=f"mgr:payok:{p}:{app.payment_receipt_version}" if app.payment_stages else f"mgr:payok:{p}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="❌ Оплата не подтверждена",
                        callback_data=f"mgr:payno:{p}:{app.payment_receipt_version}" if app.payment_stages else f"mgr:payno:{p}",
                    )
                ],
            ]
        )
    if forum_enabled() and app:
        if forum_topic_linked(app) and app.forum_topic_closed:
            rows.append(
                [
                    InlineKeyboardButton(
                        text="📂 Тема закрыта",
                        callback_data=f"mgr:topic:{p}",
                    )
                ]
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text="🗑 Удалить тему",
                        callback_data=f"mgr:delforum:{p}",
                    )
                ]
            )
        else:
            topic_btn = (
                InlineKeyboardButton(
                    text="📂 Тема в группе", callback_data=f"mgr:topic:{p}"
                )
                if not topic_is_open(app)
                else InlineKeyboardButton(
                    text="📂 Тема открыта", callback_data=f"mgr:topic:{p}"
                )
            )
            rows.append([topic_btn])
    quote_btn = (
        [
            InlineKeyboardButton(text="💰 Цена", callback_data=f"mgr:quote:{p}"),
        ]
        if app and app.status == "awaiting_price"
        else []
    )
    if in_chat:
        hist_quote = [
            InlineKeyboardButton(
                text="📜 История", callback_data=f"mgr:history:{p}"
            ),
            *quote_btn,
        ]
        rows.append(hist_quote if len(hist_quote) > 1 else hist_quote[:1])
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text="💬 Чат в боте", callback_data=f"mgr:enter:{p}"
                )
            ]
        )
        hist_quote = [
            InlineKeyboardButton(
                text="📜 История", callback_data=f"mgr:history:{p}"
            ),
            *quote_btn,
        ]
        rows.append(hist_quote if len(hist_quote) > 1 else hist_quote[:1])
        terminal_btns: list[InlineKeyboardButton] = []
        if app and app.status in store._MANAGER_MAY_REFUSE_STATUSES:
            terminal_btns.append(
                InlineKeyboardButton(
                    text="🚫 Отказ",
                    callback_data=f"mgr:refuseapp:{p}",
                )
            )
        if app and app.status in store._MANAGER_MAY_COMPLETE_STATUSES:
            terminal_btns.append(
                InlineKeyboardButton(
                    text="✅ Завершить",
                    callback_data=f"mgr:completeapp:{p}",
                )
            )
        if terminal_btns:
            terminal_btns.extend(
                [
                    InlineKeyboardButton(
                        text="← Новые", callback_data="mgr:newpool"
                    ),
                    InlineKeyboardButton(
                        text="← В работе", callback_data="mgr:mywork"
                    ),
                ]
            )
            rows.append(terminal_btns)
    return InlineKeyboardMarkup(inline_keyboard=rows)
