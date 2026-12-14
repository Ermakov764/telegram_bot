"""Versioned specifications and executor consent for individual stages."""
import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from bot import manager_panel as panel
from bot.config import settings
from bot.formatting import escape_html
from bot.manager_panel_commands import integer, order_for, require, text_value
from bot.storage import store, utc_now_iso
from bot.webapp_auth import is_executor

router = Router(name="manager_stage_specs")
log = logging.getLogger(__name__)


def selected_package(st, app, index, version):
    catalog = panel.file_catalog(st, app)
    files = []
    for key, metadata in app.manager_panel.get("materials", {}).items():
        if metadata.get("selected") and metadata.get("status") == "accepted" and metadata.get("stage", "all") in {"all", str(index)}:
            require(key in catalog and catalog[key]["category"] == "material", "Материал недоступен")
            files.append({"id": key, "name": catalog[key]["name"], "note": metadata.get("executorNote", ""), "stage": str(index)})
    return {"version": version, "files": files, "at": utc_now_iso()}


async def update_spec(st, app, user, payload):
    order = order_for(st, app)
    index = integer(payload.get("stage"), "этап")
    require(index < len(app.payment_stages) and index >= app.current_stage, "Этап недоступен", 409)
    stage = app.payment_stages[index]
    require(stage.get("status") in {"pending", "awaiting_payment"} and order.status not in {"closed", "cancelled", "refund_pending"}, "Работа по этапу уже началась", 409)
    require(stage.get("revision_state") != "pending", "Дождитесь решения по текущей редакции", 409)
    description = text_value(payload, "text", "техническое задание", limit=1000)
    reason = text_value(payload, "reason", "причину изменения", limit=1000)
    require(payload.get("updatePackage") or description != stage["description"], "Техническое задание не изменилось")
    version = stage.get("spec_version", 1) + 1
    package = selected_package(st, app, index, version) if payload.get("updatePackage") else stage.get("material_package") or app.manager_panel.get("package", {"files": []})
    committed = stage.get("committed_description", stage["description"])
    stage.setdefault("spec_history", []).append({"version": version - 1, "before": committed, "after": description, "reason": reason, "time": utc_now_iso()})
    stage.setdefault("committed_description", committed)
    stage.update(spec_version=version, pending_material_package=package, pending_spec_description=description)
    executor_id = stage.get("executor_id") or order.executor_telegram_id
    if executor_id:
        stage["description"] = committed
    else:
        stage["description"] = description
        stage["committed_description"] = description
    if executor_id and executor_id not in stage.get("excluded_executor_ids", []):
        stage.update(executor_id=executor_id, revision_state="pending")
        stage["spec_offers"] = [{"executor_id": executor_id, "version": version, "status": "pending", "notified": False}]
    else:
        stage.update(executor_id=None, revision_state="search")
        create_stage_offers(st, app, stage, version)
    st.save()


def create_stage_offers(st, app, stage, version):
    order = st.order_for_application(app.id)
    excluded = set(stage.get("excluded_executor_ids", [])) | set(st.executor_paused)
    if not settings.allow_self_assignment:
        excluded.update({app.customer_telegram_id, order.manager_telegram_id})
    stage["spec_offers"] = [{"executor_id": uid, "version": version, "status": "pending", "notified": False} for uid in sorted(settings.executor_ids()) if uid not in excluded and st.get_role(uid) == "executor"]


def activate_stage_executor(st, app, order, stage):
    executor_id = stage.get("executor_id")
    if order.executor_telegram_id != executor_id:
        order.assignment_version += 1
        order.executor_notice_message_id = None
        order.executor_telegram_id = executor_id
        from bot.notification_access import cancel_pending_for_application

        cancel_pending_for_application(
            application_id=app.id,
            order_id=order.id,
            keep_recipient=executor_id,
            role="executor",
            reason="assignment_changed",
        )
    if stage.get("paid_at"):
        order.status = "in_progress"
        stage["executor_notice_pending"] = True
    if stage.get("executor_deadline"):
        order.deadline_at = stage["executor_deadline"]


async def notify_stage_specs(bot, st=store):
    for app in list(st.applications.values()):
        order = st.order_for_application(app.id)
        if not order or order.status in {"closed", "cancelled", "refund_pending"}:
            continue
        for index, stage in enumerate(app.payment_stages):
            for offer in stage.get("spec_offers", []):
                if offer["status"] != "pending" or offer.get("notified"):
                    continue
                prefix = f"stagespec:{app.id[:8]}:{index}:{offer['version']}"
                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="📎 Материалы этапа", callback_data=prefix + ":files")],
                    [InlineKeyboardButton(text="✅ Согласен", callback_data=prefix + ":accept"), InlineKeyboardButton(text="Отказаться", callback_data=prefix + ":reject")],
                ])
                text = f"Заявка {app.id[:8]} · этап {index + 1} · ТЗ v{offer['version']}\n{escape_html(stage['description'])}\nВознаграждение {stage.get('executor_fee_kopecks', 0) / 100:g} ₽\nСрок {escape_html(stage.get('executor_deadline', 'уточните у менеджера'))}\nРабота начинается после подтверждения оплаты этапа."
                try:
                    from bot.notification_queue import send_or_enqueue

                    await send_or_enqueue(bot, f"stage-spec:{app.id}:{index}:{offer['version']}:{offer['executor_id']}", offer["executor_id"], text, reply_markup=keyboard,
                                          application_id=app.id, order_id=order.id,
                                          required_role="executor",
                                          assignment_version=order.assignment_version)
                except Exception:
                    log.exception("Stage specification notification pending")
                    continue
                offer["notified"] = True
                st.save()


@router.callback_query(F.data.startswith("stagespec:"))
async def stage_spec_callback(callback: CallbackQuery):
    parts = (callback.data or "").split(":")
    if len(parts) != 5 or not parts[2].isdigit() or not parts[3].isdigit():
        return await callback.answer("Предложение недоступно", show_alert=True)
    _, prefix, raw_index, raw_version, action = parts
    app = store.find_by_id_prefix(prefix)
    index, version = int(raw_index), int(raw_version)
    if not app or index >= len(app.payment_stages):
        return await callback.answer("Этап недоступен", show_alert=True)
    order = store.order_for_application(app.id)
    stage = app.payment_stages[index]
    uid = callback.from_user.id
    offer = next((item for item in stage.get("spec_offers", []) if item["executor_id"] == uid and item["version"] == version and item["status"] == "pending"), None)
    if not order or order.status in {"closed", "cancelled", "refund_pending"} or not offer or stage.get("spec_version") != version or not is_executor(uid):
        return await callback.answer("Предложение уже изменилось", show_alert=True)
    if action == "files":
        package = stage.get("pending_material_package") or stage.get("material_package") or app.manager_panel.get("package", {})
        catalog = panel.file_catalog(store, app)
        await callback.answer()
        for entry in package.get("files", []):
            item = catalog.get(entry["id"])
            if item and entry.get("stage", "all") in {"all", str(index)}:
                sender = callback.bot.send_photo if item.get("kind") == "photo" else callback.bot.send_document
                await sender(uid, item["file_id"], caption=escape_html(entry.get("note", ""))[:1024] or None)
        return
    if action == "accept":
        if uid in store.executor_paused:
            return await callback.answer("Сначала включите готовность принимать работу", show_alert=True)
        offer["status"] = "accepted"
        for other in stage["spec_offers"]:
            if other is not offer and other["status"] == "pending":
                other["status"] = "expired"
        stage.update(executor_id=uid, revision_state="accepted")
        stage["material_package"] = stage.pop("pending_material_package", stage.get("material_package", {}))
        proposed = stage.pop("pending_spec_description", None)
        if proposed:
            stage["description"] = proposed
            stage["committed_description"] = proposed
        if index == app.current_stage:
            activate_stage_executor(store, app, order, stage)
        panel.audit(app, uid, f"Исполнитель согласовал этап {index + 1}, ТЗ v{version}")
    elif action == "reject":
        offer["status"] = "rejected"
        stage.setdefault("excluded_executor_ids", []).append(uid)
        if stage.get("revision_state") == "pending":
            stage.update(executor_id=None, revision_state="search")
            create_stage_offers(store, app, stage, version)
        panel.audit(app, uid, f"Исполнитель отказался от этапа {index + 1}, ТЗ v{version}")
    else:
        return await callback.answer("Действие недоступно", show_alert=True)
    store.save()
    from bot.panel_feed import touch_manager_panel_feed

    touch_manager_panel_feed()
    await callback.answer("Решение сохранено")
    await callback.message.answer("Решение по этапу передано менеджеру.")
