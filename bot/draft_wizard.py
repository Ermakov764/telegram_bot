"""Экран и календарь мастера заявки. Данные заявки сохраняются в store."""

from calendar import monthcalendar
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardRemove,
)

from bot.draft_flow_track import draft_track_id
from bot.formatting import escape_html
from bot.states import NewApplication
from bot.storage import store
from bot.work_types import WORK_TYPES

MOSCOW = ZoneInfo("Europe/Moscow")
MONTHS = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)
LABELS = {
    "work_type": "Вид работы",
    "topic": "Тема",
    "discipline": "Дисциплина",
    "customer_deadline": "Дата сдачи",
    "deadline_time": "Время сдачи",
    "description": "Пожелания",
    "complexity": "Сложность",
    "positions": "Позиции",
    "page_count": "Количество страниц",
    "journal": "Журнал",
    "parts_count": "Количество частей",
    "part_titles": "Названия частей",
    "attachments": "Материалы",
}
PROMPTS = {
    "work_type": "Выберите вид работы.",
    "topic": "Напишите тему работы, от 3 до 500 символов.",
    "discipline": "Напишите дисциплину или предмет.",
    "customer_deadline": "Когда нужна готовая работа? Время выберем следующим шагом.\nМожно написать дату, например 22.12, 22.12.26, или «завтра».",
    "deadline_time": "К какому времени нужна работа? Время московское.\nВыберите вариант или напишите время, например 10:30.",
    "description": "Добавьте пожелания к работе или нажмите «Пропустить».",
    "complexity": "Выберите сложность работы.",
    "positions": "Укажите от 1 до 5 позиций, каждую с новой строки.\nНапример\nМеханика — Физика",
    "page_count": "Напишите количество страниц, от 1 до 10000.",
    "journal": "Напишите название журнала или нажмите «Пропустить».",
    "parts_count": "Выберите количество частей или глав.",
    "part_titles": "Напишите названия частей, каждое с новой строки.",
}


def local_now():
    return datetime.now(MOSCOW)


def date_label(value: date) -> str:
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def parse_date(text: str, now=None) -> date:
    today = (now or local_now()).astimezone(MOSCOW).date()
    value = text.strip().lower()
    if value in ("сегодня", "завтра", "послезавтра"):
        return today + timedelta(days=("сегодня", "завтра", "послезавтра").index(value))
    parts = value.split(".")
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
        raise ValueError(
            "Укажите дату, например 22.12.2026, или выберите её в календаре."
        )
    year = today.year
    if len(parts) == 3:
        if len(parts[2]) not in (2, 4):
            raise ValueError("Год можно указать двумя или четырьмя цифрами.")
        year = int(parts[2]) + (2000 if len(parts[2]) == 2 else 0)
    try:
        result = date(year, int(parts[1]), int(parts[0]))
        if len(parts) == 2 and result < today:
            result = date(year + 1, result.month, result.day)
        return result
    except ValueError:
        raise ValueError("Такой даты нет. Проверьте день и месяц.") from None


def deadline_value(day: str, clock: str, now=None) -> str:
    try:
        hour, minute = clock.strip().split(":")
        value = datetime.combine(
            date.fromisoformat(day), time(int(hour), int(minute)), MOSCOW
        )
    except (ValueError, TypeError):
        raise ValueError("Напишите время в формате 10:30.") from None
    earliest = (now or local_now()) + timedelta(hours=24)
    if value < earliest:
        if earliest.second or earliest.microsecond:
            earliest += timedelta(minutes=1)
        earliest = earliest.replace(second=0, microsecond=0)
        raise ValueError(
            f"Ближайший доступный срок — {date_label(earliest.date())}, {earliest:%H:%M} МСК. Выберите более позднее время или измените дату."
        )
    return value.astimezone(timezone.utc).isoformat()


def steps(app) -> list[str]:
    result = ["work_type", "topic"]
    if app.detailed_form:
        result += ["discipline", "customer_deadline", "deadline_time"]
    result += ["description"]
    if app.detailed_form and app.work_type_code in ("lab", "practice"):
        result += ["complexity", "positions"]
    if app.detailed_form and app.work_type_code == "formatting":
        result += ["page_count"]
    if app.detailed_form and app.work_type_code == "article_rinc":
        result += ["journal"]
    if app.work_type_code in ("thesis_higher", "thesis_spo", "article_vak1"):
        result += ["parts_count"]
        if app.detailed_form:
            result += ["part_titles"]
    return result + ["attachments"]


def completed(app, step: str) -> bool:
    fields = {
        "work_type": app.work_type_code,
        "topic": app.topic,
        "discipline": app.discipline,
        "customer_deadline": app.customer_deadline_at,
        "deadline_time": app.customer_deadline_at,
        "description": app.description,
        "parts_count": app.parts_count,
        "attachments": app.draft_attachments,
    }
    if step == "part_titles":
        return len(app.work_details.get("parts", [])) == app.parts_count and bool(
            app.parts_count
        )
    if step == "journal":
        return "journal_target" in app.work_details
    return bool(fields.get(step) if step in fields else app.work_details.get(step))


def button(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def navigation(app, step):
    sequence = steps(app)
    index = sequence.index(step)
    row = []
    if index:
        row.append(button("Назад", f"draft:step:{sequence[index - 1]}"))
    row.append(button("Отменить заявку", "app:cancel"))
    return row


def step_keyboard(app, step):
    rows = []
    if step == "work_type":
        rows = [[button(name, f"wt:{code}")] for code, name, _ in WORK_TYPES]
    elif step == "customer_deadline":
        rows = [
            [
                button("Через 3 дня", "draft:days:3"),
                button("Через неделю", "draft:days:7"),
            ],
            [button("Через 2 недели", "draft:days:14")],
            [button("Выбрать дату", "draft:calendar:current")],
        ]
    elif step == "deadline_time":
        rows = [
            [button(label, f"draft:time:{clock}")]
            for label, clock in [
                ("Утром · 09:00", "09:00"),
                ("Днём · 15:00", "15:00"),
                ("Вечером · 21:00", "21:00"),
            ]
        ]
        rows.append([button("Указать время", "draft:manual_time")])
    elif step in ("description", "journal"):
        rows = [[button("Пропустить", "draft:skip")]]
    elif step == "complexity":
        rows = [
            [button(value.capitalize(), f"draft:complexity:{value}")]
            for value in ("простая", "средняя", "сложная")
        ]
    elif step == "parts_count":
        rows = [
            [button(str(n), f"parts:{n}") for n in group]
            for group in ((2, 3, 4), (5, 6, 7), (8, 9, 10))
        ]
    if step not in ("customer_deadline", "deadline_time") and completed(app, step):
        rows.append([button("Продолжить", "draft:next")])
    rows.append(navigation(app, step))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def calendar_keyboard(year: int, month: int):
    month_start = date(year, month, 1)
    previous = month_start - timedelta(days=1)
    following = (month_start + timedelta(days=32)).replace(day=1)
    rows = [
        [
            button("‹", f"draft:calendar:{previous:%Y-%m}"),
            button(f"{month:02d}.{year}", "draft:noop"),
            button("›", f"draft:calendar:{following:%Y-%m}"),
        ],
        [
            button(day, "draft:noop")
            for day in ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
        ],
    ]
    today = local_now().date()
    for week in monthcalendar(year, month):
        rows.append(
            [
                button(
                    str(day) if day else "·",
                    (
                        f"draft:date:{year:04d}-{month:02d}-{day:02d}"
                        if day and date(year, month, day) >= today
                        else "draft:noop"
                    ),
                )
                for day in week
            ]
        )
    rows.append(
        [
            button("Назад", "draft:step:customer_deadline"),
            button("Отменить заявку", "app:cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def hide_main_menu(target, state, uid):
    old = store.get_customer_menu_anchor(uid)
    if old:
        try:
            await target.bot.delete_message(chat_id=target.chat.id, message_id=old)
        except TelegramBadRequest:
            pass
        store.clear_customer_menu_anchor(uid)
    sent = await target.answer("Оформляем заявку…", reply_markup=ReplyKeyboardRemove())
    await state.update_data(draft_keyboard_mid=sent.message_id)
    await draft_track_id(state, sent.message_id)


async def render(target, state, text, keyboard, *, move=False):
    data = await state.get_data()
    mid = data.get("draft_screen_mid")
    if mid and not move:
        try:
            await target.bot.edit_message_text(
                text, chat_id=target.chat.id, message_id=mid, reply_markup=keyboard
            )
            return mid
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return mid
    sent = await target.answer(text, reply_markup=keyboard)
    await state.update_data(draft_screen_mid=sent.message_id)
    await draft_track_id(state, sent.message_id)
    for old in {mid, data.get("draft_keyboard_mid")} - {None, sent.message_id}:
        try:
            await target.bot.delete_message(chat_id=target.chat.id, message_id=old)
        except TelegramBadRequest:
            pass
    return sent.message_id


async def show_step(target, state, app, step, *, error=""):
    await state.set_state(getattr(NewApplication, step))
    data = await state.get_data()
    lines = [f"<b>Новая заявка · {LABELS[step]}</b>"]
    if app.work_type_name:
        lines.append(escape_html(app.work_type_name))
    if app.topic:
        lines.append(f"Тема — {escape_html(app.topic[:150])}")
    if app.discipline:
        lines.append(f"Дисциплина — {escape_html(app.discipline)}")
    if step == "deadline_time" and data.get("draft_date"):
        lines.append(
            f'Дата сдачи — {date_label(date.fromisoformat(data["draft_date"]))}'
        )
    if app.customer_deadline_at and step not in ("customer_deadline", "deadline_time"):
        value = datetime.fromisoformat(app.customer_deadline_at).astimezone(MOSCOW)
        lines.append(f"Срок — {date_label(value.date())}, {value:%H:%M} МСК")
    lines += ["", PROMPTS[step]]
    if step == "part_titles":
        lines.append(f"Количество частей — {app.parts_count}.")
    if error:
        lines += ["", escape_html(error)]
    await render(target, state, "\n".join(lines), step_keyboard(app, step))
