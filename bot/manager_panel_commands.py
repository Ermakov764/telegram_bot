"""Validated mutations used by the manager panel.

Actions reuse storage transitions and Telegram delivery paths used by the bot.
"""
from __future__ import annotations

from bot.api_errors import call_domain_async

from bot.domain_statuses import TERMINAL_STATUSES

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException

from bot import manager_panel as panel
from bot.config import settings
from bot.storage import utc_now_iso

from bot.crm_validators import money_integer as integer, require, telegram_id, text_value
from bot.manager_outbox_delivery import flush_outbox
from bot.manager_quote_validation import validated_quote


def order_for(st, app):
    order = st.order_for_application(app.id)
    require(order is not None, "Заказ ещё не создан", 409)
    return order


async def claim(st, app, user, payload):
    ok, error = st.claim_application(app.id, user.telegram_id)
    require(ok, "Заявку уже взял другой менеджер" if error == "TASK_ALREADY_CLAIMED" else "Заявка недоступна", 409)


async def note(st, app, user, payload):
    text = text_value(payload, "text", "текст заметки")
    app.manager_panel.setdefault("notes", []).append({"id": uuid4().hex, "text": text, "author": f"Менеджер {user.telegram_id}", "time": utc_now_iso()})


async def transfer(st, app, user, payload):
    manager_id = telegram_id(payload.get("managerId"), "менеджер")
    managers = settings.manager_ids()
    require(manager_id in managers, "Менеджер недоступен")
    require(manager_id != user.telegram_id, "Выберите другого менеджера")
    reason = text_value(payload, "reason", "причину передачи", limit=1000)
    order = st.order_for_application(app.id)
    for task in st.work_tasks.values():
        if task.entity_id in {app.id, order.id if order else None} and task.status in {"queued", "claimed"}:
            task.claimed_by = manager_id
            task.status = "claimed"
            task.updated_at = utc_now_iso()
    app.manager_panel.setdefault("transfers", []).append({"from": user.telegram_id, "to": manager_id, "reason": reason, "time": utc_now_iso()})
    app.manager_panel["owner_id"] = manager_id
    for event in app.manager_panel.get("outbox", []):
        if event.get("pending") and event.get("kind") == "manager_materials":
            event["recipient"] = manager_id
    if order:
        order.manager_telegram_id = manager_id
    app.manager_panel.pop("quote_draft", None)
    from bot.notification_access import cancel_pending_for_application

    cancel_pending_for_application(
        application_id=app.id,
        order_id=order.id if order else None,
        keep_recipient=manager_id,
        role="manager",
        reason="assignment_changed",
    )
    panel.audit(app, user.telegram_id, f"Передано менеджеру {manager_id}. {reason}")


def store_quote_draft(st, app, user, values: dict) -> dict:
    import json

    from bot import manager_panel as panel

    require(app.status in ("awaiting_price", "awaiting_payment"), "Условия уже зафиксированы", 409)
    require(isinstance(values, dict), "Некорректный черновик")
    require(len(json.dumps(values, ensure_ascii=False)) <= 100_000, "Черновик слишком большой")
    draft = {
        "number": app.manager_panel.get("quote_draft", {}).get("number") or app.id[:8],
        "values": values,
        "files": [],
        "edit": app.status == "awaiting_payment",
        "saved_at": utc_now_iso(),
        "saved_by": user.telegram_id,
        "base_revision": panel.revision(st, app),
    }
    app.manager_panel["quote_draft"] = draft
    st.save()
    return draft


async def quote_draft(st, app, user, payload):
    values = payload.get("values")
    store_quote_draft(st, app, user, values)


async def quote(st, app, user, payload, *, deliver: bool = True):
    require(app.status in ("awaiting_price", "quote_sent", "awaiting_requisites", "awaiting_payment") and not st.has_open_payment_verify(app.id) and not st.order_for_application(app.id), "Изменение условий доступно до оплаты", 409)
    raw_values = payload.get("values", payload)
    if isinstance(raw_values, dict) and raw_values.get("tariffCode"):
        from bot.pricing import quote_from_tariff

        tariff = quote_from_tariff(
            st,
            str(raw_values.get("tariffCode")),
            complexity=str((app.work_details or {}).get("complexity") or ""),
            pages=int((app.work_details or {}).get("page_count") or 0),
        )
        require(tariff, "Тариф не найден", 404)
        raw_values = {**raw_values, "price": str(tariff["price_rub"]), "tariff": tariff}
        if not raw_values.get("fee"):
            raw_values["fee"] = str(round(tariff["price_rub"] * 0.3))
        payload = {**payload, "values": raw_values}
    values, price, fee, title, description, requisites, client_due, executor_due, stages, stage_mode = validated_quote(payload)
    files = panel.file_catalog(st, app)
    selected = [key for key, item in app.manager_panel.get("materials", {}).items() if item.get("selected")]
    require(all(key in files and files[key]["category"] == "material" and app.manager_panel["materials"][key].get("status") == "accepted" for key in selected), "В ТЗ можно включить только одобренные материалы")
    app.topic, app.description, app.customer_deadline_at = title, description, client_due
    app.manager_panel.update(executor_fee_kopecks=fee * 100, executor_deadline=executor_due,
                             payment_comment=str(values.get("paymentComment", ""))[:2000],
                             requisites_template=str(values.get("reqTemplate") or requisites)[:2000],
                             settlement_per_stage=bool(stages))
    app.payment_stages = []
    app.current_stage = 0
    from bot.pricing import quote_snapshot

    updated = st.set_quoted(
        app.id,
        price,
        payment_requisites=requisites,
        payment_stages=stages,
        schedule_mode="custom" if stages else stage_mode,
        require_acceptance=False,
        quote_snapshot=quote_snapshot(
            st, price_rub=price, executor_fee_kopecks=fee * 100,
            tariff=values.get("tariff") if isinstance(values.get("tariff"), dict) else None,
        ),
        actor_id=user.telegram_id,
    )
    require(updated is not None, "Не удалось сохранить условия", 409)
    package = {"version": 1, "files": [{"id": key, "name": files[key]["name"], "note": app.manager_panel["materials"][key].get("executorNote", ""),
                                         "stage": app.manager_panel["materials"][key].get("stage", "all")} for key in selected], "at": utc_now_iso()}
    app.manager_panel["package"] = package
    app.manager_panel.setdefault("packages", []).append(package)
    app.manager_panel.pop("quote_draft", None)
    quote_line = f"Согласована цена: {price} ₽. К оплате сейчас {app.amount_due()} ₽."
    st.log_manager_out(app.id, quote_line,
                       customer_telegram_id=app.customer_telegram_id,
                       manager_telegram_id=user.telegram_id, kind="quote")
    st.push_customer_message(app.customer_telegram_id, quote_line,
                             kind="quote", application_id=app.id)
    from bot.crm_outbox import append_manager_outbox

    append_manager_outbox(app, kind="quote")
    st.save()
    if deliver:
        await flush_outbox(st, app)


async def payment_verify(st, app, user, payload):
    from bot.manager_finance_service import verify_manager_payment

    await call_domain_async(verify_manager_payment, st, app, user, payload)


async def payment_reject(st, app, user, payload):
    from bot.manager_finance_service import reject_manager_payment

    await call_domain_async(reject_manager_payment, st, app, user, payload)


async def material_update(st, app, user, payload):
    file_id = payload.get("fileId")
    catalog = panel.file_catalog(st, app)
    require(file_id in catalog and catalog[file_id]["category"] == "material", "Материал не найден", 404)
    require(app.status not in TERMINAL_STATUSES, "Заявка завершена", 409)
    values = payload.get("values", {})
    require(isinstance(values, dict), "Некорректные свойства материала")
    allowed = {"status", "selected", "stage", "internal", "executorNote", "rejectReason", "supersedes"}
    require(set(values) <= allowed, "Неизвестное свойство материала")
    item = dict(app.manager_panel.get("materials", {}).get(file_id, {"status": "new", "selected": False, "stage": "all"}))
    if values.get("status") == "deleted" and item["status"] != "deleted":
        order = st.order_for_application(app.id)
        if order:
            for submission in st.submissions_for_order(order.id):
                manifest = submission.get("delivery") or {}
                if file_id in manifest.get("ids", []):
                    require(False, "Файл входит в выданный комплект и не может быть удалён", 409)
        item["previousStatus"] = item["status"]
        item["deletedAt"] = utc_now_iso()
        item["deletedBy"] = str(user.telegram_id)
    item.update(values)
    previous = item.get("supersedes")
    seen = {file_id}
    while previous:
        require(previous in catalog and catalog[previous]["category"] == "material" and previous not in seen, "Некорректная цепочка версий")
        seen.add(previous)
        previous = app.manager_panel.get("materials", {}).get(previous, {}).get("supersedes")
    require(item["status"] in {"new", "accepted", "excluded", "deleted"}, "Неизвестный статус материала")
    if item["status"] == "excluded":
        require(isinstance(item.get("rejectReason"), str) and bool(item["rejectReason"].strip()), "Укажите причину отклонения")
    if item["status"] != "accepted":
        item["selected"] = False
    require(isinstance(item["selected"], bool), "Некорректный выбор файла")
    for key in ("internal", "executorNote", "rejectReason"):
        require(isinstance(item.get(key, ""), str) and len(item.get(key, "")) <= 4000, "Комментарий слишком длинный")
    require(item["stage"] == "all" or str(item["stage"]) in {str(index) for index in range(len(app.payment_stages))}, "Этап не найден")
    app.manager_panel.setdefault("materials", {})[file_id] = item
    from bot.entity_versions import bump_entity_version

    bump_entity_version(app.manager_panel, "materials")
    if values.get("status") == "excluded":
        from bot.crm_outbox import append_manager_outbox

        append_manager_outbox(
            app,
            kind="text",
            recipient=app.customer_telegram_id,
            text=f'Материал «{catalog[file_id]["name"]}» по заявке {app.id[:8]} отклонён. {item["rejectReason"]}',
        )
        st.save()
        await flush_outbox(st, app)


async def message_send(st, app, user, payload):
    role = payload.get("role")
    require(role in {"customer", "executor"}, "Укажите собеседника")
    text = (payload.get("text") or "").strip()
    require(text and len(text) <= 4000, "Введите сообщение длиной до 4000 символов")
    reply_to = (payload.get("replyToMsgId") or "").strip() or None
    from bot.bot_client import with_bot as _with_bot
    if role == "customer":
        if reply_to and not st.inbox_row_by_msg_id(app.id, reply_to):
            reply_to = None
        from bot.manager_chat import deliver_to_customer
        async def send(bot):
            ok, _ = await deliver_to_customer(
                bot,
                application_id=app.id,
                customer_id=app.customer_telegram_id,
                manager_id=user.telegram_id,
                text=text,
                reply_to_msg_id=reply_to,
            )
            require(ok, "Не удалось отправить сообщение заказчику", 502)
        await _with_bot(send)
        return
    order = order_for(st, app)
    require(order.executor_telegram_id, "Исполнитель ещё не назначен", 409)
    if order.status in st._TERMINAL_ORDER_STATUSES:
        raise HTTPException(409, "Заказ закрыт")
    conversation = st.executor_conversation_for(order.id, order.executor_telegram_id)
    if reply_to and not any(row.get("id") == reply_to for row in conversation):
        reply_to = None
    row = st.add_executor_message(order.id, "manager", user.telegram_id, text, reply_to_msg_id=reply_to)
    from bot.executor_notify import notify_executor_messages
    try:
        await _with_bot(lambda bot: notify_executor_messages(bot, order.executor_telegram_id))
    except Exception:
        pass
    if not row:
        raise HTTPException(502, "Не удалось сохранить сообщение")


async def conversation_read(st, app, user, payload):
    role = payload.get("role", "customer")
    require(role in ("customer", "executor"), "Диалог не найден")
    app.manager_panel.setdefault("read_at", {}).setdefault(str(user.telegram_id), {})[role] = utc_now_iso()
    unread = app.manager_panel.setdefault("unread", {}).setdefault(str(user.telegram_id), {})
    if isinstance(unread, bool):
        app.manager_panel["unread"][str(user.telegram_id)] = {}
        unread = app.manager_panel["unread"][str(user.telegram_id)]
    unread.pop(role, None)
    if not unread:
        app.manager_panel["unread"].pop(str(user.telegram_id), None)
    order = st.order_for_application(app.id)
    if role == "executor" and order and order.executor_telegram_id:
        for row in st.executor_conversation_for(order.id, order.executor_telegram_id):
            row["manager_read"] = True


async def conversation_unread(st, app, user, payload):
    role = payload.get("role", "customer")
    require(role in ("customer", "executor"), "Диалог не найден")
    bucket = app.manager_panel.setdefault("unread", {}).setdefault(str(user.telegram_id), {})
    if isinstance(bucket, bool):
        bucket = {}
        app.manager_panel["unread"][str(user.telegram_id)] = bucket
    bucket[role] = True


async def assignment_reject(st, app, user, payload):
    order = order_for(st, app)
    reason = text_value(payload, "reason", "причину отказа", limit=1000)
    current_submissions = [row for row in st.submissions_for_order(order.id)
                           if row.get("stage", 0) == app.current_stage]
    require(order.status in ("in_progress", "reassignment_pending") and not current_submissions,
            "Отказ доступен при согласовании до сдачи работы", 409)
    order.status = "reassignment_pending"
    order.reassignment_reason = reason
    updated, error = st.reassign_executor(order.id, user.telegram_id)
    require(updated, error or "Переназначение недоступно", 409)


async def send_requisites(st, app, user, payload):
    requisites = payload.get("requisites")
    updated, error = st.send_requisites(
        app.id,
        user.telegram_id,
        None if requisites is None else str(requisites),
    )
    require(updated, error or "Реквизиты недоступны", 409)
    line = f"Реквизиты отправлены. К оплате {app.amount_due()} ₽."
    st.log_manager_out(
        app.id, line, customer_telegram_id=app.customer_telegram_id,
        manager_telegram_id=user.telegram_id, kind="quote",
    )
    st.push_customer_message(
        app.customer_telegram_id, line, kind="quote", application_id=app.id,
    )
    st.save()


async def request_materials(st, app, user, payload):
    comment = text_value(payload, "comment", "что нужно добавить", limit=2000)
    updated, error = st.request_materials(app.id, user.telegram_id, comment)
    require(updated, error or "Запрос материалов недоступен", 409)


async def payment_extend(st, app, user, payload):
    from bot.payment_schedule import extend_payment

    days = integer(payload.get("days") or 2, "срок продления", minimum=1)
    reason = text_value(payload, "reason", "причину продления", limit=500)
    stage, error = extend_payment(
        app, app.current_stage, days=days, reason=reason,
        manager_id=user.telegram_id, store=st,
    )
    require(stage, error or "Продление недоступно", 409)
    from bot.audit import record_audit

    record_audit(
        st, action="payment.extended", entity_type="payment",
        entity_id=str(stage.get("payment_code")), actor_id=user.telegram_id,
        actor_role="manager", new_value={"due_at": stage.get("due_at"), "days": days},
        reason=reason, source="manager_panel",
    )
    st.push_customer_message(
        app.customer_telegram_id,
        f"Срок платежа {stage.get('payment_code')} продлён на {days} дн. "
        f"Новая дата: {stage.get('due_at')}.",
        kind="message", application_id=app.id,
    )
    st.save()


async def material_select_approved(st, app, user, payload):
    catalog = panel.file_catalog(st, app)
    for key, item in catalog.items():
        if item["category"] == "material":
            metadata = app.manager_panel.setdefault("materials", {}).setdefault(key, {"status": "new", "stage": "all"})
            metadata["selected"] = metadata["status"] == "accepted"


async def material_restore(st, app, user, payload):
    item = app.manager_panel.get("materials", {}).get(payload.get("fileId"))
    require(item and item.get("status") == "deleted", "Файл отсутствует в корзине", 409)
    item["status"] = item.pop("previousStatus", "new")
    item.pop("deletedAt", None)
    item.pop("deletedBy", None)
    item["selected"] = False


async def create_material_link(st, app, user, payload):
    import secrets
    from datetime import timedelta
    require(app.status not in TERMINAL_STATUSES, "Заявка завершена", 409)
    require(settings.webapp_public_url.startswith("https://"), "Задайте HTTPS-адрес панели в WEBAPP_PUBLIC_URL", 409)
    app.manager_panel["share_token"] = secrets.token_urlsafe(32)
    app.manager_panel["share_expires_at"] = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()


async def extend_material_link(st, app, user, payload):
    from datetime import timedelta
    require(app.status not in TERMINAL_STATUSES, "Заявка завершена", 409)
    require(app.manager_panel.get("share_token"), "Ссылка ещё не создана", 409)
    days = integer(payload.get("days") or 30, "срок продления", minimum=1)
    require(days <= 90, "Срок продления не более 90 дней")
    app.manager_panel["share_expires_at"] = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


async def revoke_material_link(st, app, user, payload):
    app.manager_panel.pop("share_token", None)
    app.manager_panel.pop("share_expires_at", None)


async def send_material_link(st, app, user, payload):
    token = app.manager_panel.get("share_token")
    require(token and app.manager_panel.get("share_expires_at", "") > utc_now_iso(), "Сначала создайте действующую ссылку", 409)
    url = settings.webapp_public_url.rstrip("/") + "/materials/" + token
    from bot.crm_outbox import append_manager_outbox

    append_manager_outbox(
        app,
        kind="text",
        recipient=app.customer_telegram_id,
        text=f"Материалы к заявке {app.id[:8]} можно загрузить здесь\n{url}",
    )
    st.save()
    await flush_outbox(st, app)


async def payment_resend(st, app, user, payload):
    require(app.status == "awaiting_payment" and not st.has_open_payment_verify(app.id), "Счёт сейчас недоступен", 409)
    from bot.crm_outbox import append_manager_outbox

    append_manager_outbox(app, kind="quote")
    st.save()
    await flush_outbox(st, app)


COMMANDS = {
    "request.claim": claim, "request.transfer": transfer, "note.create": note, "message.send": message_send,
    "quote.save_draft": quote_draft, "order.create": quote, "order.update_terms": quote,
    "order.send_requisites": send_requisites, "request.materials": request_materials,
    "payment.extend": payment_extend,
    "payment.verify": payment_verify, "payment.reject": payment_reject,
    "material.update": material_update, "conversation.read": conversation_read,
    "conversation.mark_unread": conversation_unread, "assignment.reject": assignment_reject,
    "material.select_approved": material_select_approved,
    "material.restore": material_restore,
    "materials.create_link": create_material_link,
    "materials.extend_link": extend_material_link,
    "materials.revoke_link": revoke_material_link,
    "materials.send_link": send_material_link,
    "payment.resend": payment_resend,
}
