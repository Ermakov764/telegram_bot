from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.config import settings
from bot.work_types import WORK_TYPES


def role_choice_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Заказчик", callback_data="role:customer")],
            [InlineKeyboardButton(text="Исполнитель", callback_data="role:executor")],
            [InlineKeyboardButton(text="Менеджер", callback_data="role:manager")],
            [InlineKeyboardButton(text="Администратор", callback_data="role:administrator")],
            [InlineKeyboardButton(text="Суперпользователь", callback_data="role:superuser")],
        ]
    )


def main_menu_kb(role: str, *, can_switch_role: bool = False, customer_unread: int = 0, customer_review_pending: bool = False, executor_offers: int = 0, executor_unread: int = 0, executor_paused: bool = False, admin_panel: bool = False) -> ReplyKeyboardMarkup:
    if role == "customer":
        rows = [
            [KeyboardButton(text="Новая заявка")],
            [KeyboardButton(text="Мои заявки"), KeyboardButton(text="Мои заказы · проверить" if customer_review_pending else "Мои заказы")],
            [KeyboardButton(text=f"Сообщения ({customer_unread})" if customer_unread else "Сообщения")],
            [KeyboardButton(text="Оплата"), KeyboardButton(text="Написать менеджеру")],
            [KeyboardButton(text="Сменить роль")],
        ]
    elif role == "executor":
        rows = [
            [KeyboardButton(text=f"🔴 Предложения ({executor_offers})" if executor_offers else "Предложения"), KeyboardButton(text=f"🔴 Мои заказы ({executor_unread})" if executor_unread else "Мои заказы")],
            [KeyboardButton(text="Мои выплаты"), KeyboardButton(text="Написать менеджеру")],
            [KeyboardButton(text="▶️ Снять паузу" if executor_paused else "⏸ Пауза предложений")],
            [KeyboardButton(text="Сменить роль")],
        ]
    elif role == "manager":
        rows = [
            [
                KeyboardButton(text="Новые заявки"),
                KeyboardButton(text="Заявки в работе"),
            ],
            [
                KeyboardButton(text="Мои задачи"),
                KeyboardButton(text="Написать администратору"),
            ],
        ]
        pub = (settings.webapp_public_url or "").strip().rstrip("/")
        if pub:
            rows.append([KeyboardButton(text="📱 Панель")])
        if admin_panel and pub:
            rows.append([KeyboardButton(text="🛡 Админ-панель")])
        rows.append([KeyboardButton(text="Сменить роль")])
    elif role == "superuser":
        rows = []
        if (settings.webapp_public_url or "").strip():
            rows.append([KeyboardButton(text="👑 Кабинет владельца")])
            rows.append([KeyboardButton(text="🛡 Админ-панель")])
        rows.append([KeyboardButton(text="Сменить роль")])
    elif role == "administrator":
        rows = []
        if (settings.webapp_public_url or "").strip():
            rows.append([KeyboardButton(text="🛡 Админ-панель")])
        rows.append([KeyboardButton(text="Сменить роль")])
    else:
        rows = [[KeyboardButton(text="Сменить роль")]]
    if not can_switch_role:
        rows = [row for row in rows if all(button.text != "Сменить роль" for button in row)]
    if not rows:
        rows = [[KeyboardButton(text="/start")]]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def work_types_kb() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text=name, callback_data=f"wt:{code}")]
        for code, name, _ in WORK_TYPES
    ]
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="wt:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def draft_flow_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Отмена", callback_data="app:cancel")],
        ]
    )


def parts_count_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=str(n), callback_data=f"parts:{n}") for n in group]
        for group in ((2, 3, 4), (5, 6, 7), (8, 9, 10))
    ] + [[InlineKeyboardButton(text="Отмена", callback_data="app:cancel")]])


def manager_chat_room_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Завершить переписку")]],
        resize_keyboard=True,
    )


def customer_chat_room_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="История переписки")],
            [KeyboardButton(text="Завершить переписку")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Сообщение менеджеру по выбранной работе",
    )


def manager_open_kb(app_id: str, *, show_queue: bool = False) -> InlineKeyboardMarkup:
    from bot.ui_compact import manager_app_kb

    return manager_app_kb(app_id, in_chat=False)


def manager_payment_review_kb(app_id: str, receipt_version: str = "") -> InlineKeyboardMarkup:
    p = app_id[:8]
    suffix = f":{receipt_version}" if receipt_version else ""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Оплата подтверждена",
                    callback_data=f"mgr:payok:{p}{suffix}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Оплата не подтверждена",
                    callback_data=f"mgr:payno:{p}{suffix}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📋 Открыть заявку",
                    callback_data=f"mgr:open:{p}",
                )
            ],
        ]
    )


def manager_payment_decided_kb(app_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Открыть заявку",
                    callback_data=f"mgr:open:{app_id[:8]}",
                )
            ]
        ]
    )


def customer_app_kb(app_id: str) -> InlineKeyboardMarkup:
    from bot.customer_dialogue import customer_app_kb as _kb

    return _kb(app_id)


def customer_app_list_label(app) -> str:
    from bot.storage import store

    n = getattr(app, "customer_unread_manager", 0) or 0
    badge = f" · сообщений {n}" if n else ""
    order = store.order_for_application(app.id)
    ready = bool(order and order.status == "delivered" and not any(d.get("status") == "open" for d in order.disputes))
    wt = app.work_type_name or "Заявка"
    topic = (app.topic or "без темы")[:26]
    tail = "…" if len(app.topic or "") > 26 else ""
    number = f"{app.customer_number} · " if getattr(app, "customer_number", "") else ""
    return f"{number}{wt}: {topic}{tail}{badge}{' · проверить работу' if ready else ''}"


def customer_order_list_label(order) -> str:
    from bot.formatting import order_status_label

    wt = order.work_type_name or "Заказ"
    topic = (order.topic or "без темы")[:22]
    tail = "…" if len(order.topic or "") > 22 else ""
    st = order_status_label(order.status)
    mark = ""
    if order.status == "closed":
        mark = " ✓"
    elif order.status == "cancelled":
        mark = " ✗"
    number = f"{order.number} · " if getattr(order, "number", "") else ""
    return f"{number}{wt}: {topic}{tail}{mark} ({st})"


def customer_apps_list_kb(apps: list) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(
                text=customer_app_list_label(a),
                callback_data=f"cust:open:{a.id[:8]}",
            )
        ]
        for a in sorted(
            apps,
            key=lambda x: (x.customer_unread_manager, x.created_at),
            reverse=True,
        )[:10]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def manager_apps_list_kb(apps: list) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(
                text=f"{status_emoji(a.status)} {a.work_type_name}: {a.topic[:28]}…",
                callback_data=f"mgr:open:{a.id[:8]}",
            )
        ]
        for a in apps[:12]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def status_emoji(status: str) -> str:
    if status == "awaiting_price":
        return "🆕"
    if status == "awaiting_payment":
        return "💳"
    if status == "in_progress":
        return "⚙️"
    return "·"


def submit_success_kb(app_id: str) -> InlineKeyboardMarkup:
    p = app_id[:8]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Открыть заявку", callback_data=f"cust:open:{p}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Написать менеджеру", callback_data=f"cust:chat:{p}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Главное меню", callback_data="cust:home"
                ),
            ],
        ]
    )


def confirm_application_kb(*, show_back_attachments: bool = False) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if show_back_attachments:
        rows.append(
            [
                InlineKeyboardButton(
                    text="📎 Изменить вложения", callback_data="app:att:back"
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="Отправить менеджеру", callback_data="app:submit")]
    )
    rows.append([InlineKeyboardButton(text="Отменить", callback_data="app:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
