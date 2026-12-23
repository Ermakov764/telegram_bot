"""Administrator chat summaries using the same projections as the Mini App."""
from html import escape

from aiogram import F, Router
from aiogram.types import Message

from bot.admin_requests_service import get_bootstrap
from bot.menu_kb import main_menu_for_user
from bot.role_access import current_role
from bot.webapp_auth import WebAppUser, is_administration

router = Router(name="administrator")


@router.message(F.text.in_({"Сводка", "Команда", "Требует внимания", "Непрочитанные"}))
async def admin_summary(message: Message) -> None:
    uid = message.from_user.id
    if await current_role(uid) != "administrator" or not is_administration(uid):
        return
    data = await get_bootstrap(WebAppUser(telegram_id=uid, username=message.from_user.username))
    counts = data["counts"]
    summaries = {
        "Сводка": [
            f"Свободных заявок — {counts['free']}",
            f"Активных заказов — {counts['activeOrders']}",
            f"Менеджеров — {len(data['managers'])}",
            f"Исполнителей — {len(data['executors'])}",
        ],
        "Требует внимания": [
            f"Просроченных работ — {counts['late']}",
            f"Работ с потерянным назначением — {counts['orphan']}",
            f"Ожидают сверки — {counts['reconcile']}",
            f"Ожидают передачи — {data['handoffsPending']}",
        ],
        "Непрочитанные": [
            f"Сообщений от менеджеров — {data['adminUnread']}",
            f"Уведомлений — {data['noticesUnread']}",
        ],
    }
    if message.text == "Команда":
        lines = [
            f"{escape(str(manager['name'])[:80])} — заявок {manager['apps']}, "
            f"заказов {manager['orders']}, просрочек {manager['late']}"
            for manager in data['managers'][:20]
        ] or ["Менеджеры пока не назначены."]
        if len(data['managers']) > 20:
            lines.append(f"Ещё менеджеров — {len(data['managers']) - 20}. Полный список в админ-панели.")
    else:
        lines = summaries[message.text]
    await message.answer(
        f"<b>{escape(message.text)}</b>\n\n" + "\n".join(lines),
        reply_markup=main_menu_for_user(uid),
    )
