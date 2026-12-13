"""Validated mutations used by the manager panel.

Actions reuse storage transitions and Telegram delivery paths used by the bot.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from bot import manager_panel as panel
from bot.config import settings
from bot.storage import utc_now_iso

_outbox_locks: dict[str, asyncio.Lock] = {}


from bot.crm_validators import money_integer as integer, require, telegram_id
from bot.payment_verify_contract import validate_manager_payment_confirm


def date_value(value, label):
    try:
        parsed = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        raise HTTPException(422, f"Укажите {label}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("Europe/Moscow"))
    return parsed.astimezone(timezone.utc).isoformat()


def text_value(payload, key, label, *, limit=4000):
    value = payload.get(key)
    require(isinstance(value, str) and bool(value.strip()) and len(value.strip()) <= limit, f"Укажите {label}")
    return value.strip()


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


def validated_quote(payload):
    values = payload.get("values", payload)
    require(isinstance(values, dict), "Некорректная форма")
    price = integer(values.get("price"), "цену заказчика", minimum=1)
    fee = integer(values.get("fee"), "вознаграждение исполнителя")
    require(fee <= price, "Вознаграждение превышает цену заказчика")
    title = text_value(values, "orderTitle", "название", limit=300)
    description = text_value(values, "orderDesc", "техническое задание", limit=12000)
    requisites = text_value(values, "req", "реквизиты", limit=2000)
    customer_due = date_value(values.get("customerDeadline"), "срок заказчика")
    executor_due = date_value(values.get("executorDeadline") or values.get("customerDeadline"), "срок исполнителя")
    require(executor_due <= customer_due, "Срок исполнителя должен быть не позже срока заказчика")
    stages = None
    stage_mode = str(values.get("stageMode") or "single")
    if stage_mode == "stages":
        plan = values.get("stagePlan")
        require(isinstance(plan, list) and 2 <= len(plan) <= 30, "Укажите от 2 до 30 этапов")
        stages = []
        previous_due = ""
        for stage in plan:
            require(isinstance(stage, dict), "Некорректный этап")
            stage_price = integer(stage.get("price"), "цену этапа", minimum=1)
            stage_fee = integer(stage.get("fee"), "вознаграждение этапа")
            require(stage_fee <= stage_price, "Вознаграждение этапа превышает его цену")
            client_due = date_value(stage.get("clientDue"), "срок заказчика для этапа")
            exec_due = date_value(stage.get("execDue"), "срок исполнителя для этапа")
            require(exec_due <= client_due <= customer_due and previous_due <= client_due, "Проверьте последовательность сроков этапов")
            previous_due = client_due
            stages.append({"id": uuid4().hex, "name": text_value(stage, "name", "название этапа", limit=300),
                           "description": text_value(stage, "result", "результат этапа", limit=1000),
                           "amount_rub": stage_price, "executor_fee_kopecks": stage_fee * 100,
                           "customer_deadline": client_due, "executor_deadline": exec_due})
        require(sum(stage["amount_rub"] for stage in stages) == price, "Суммы этапов должны совпадать с общей ценой")
        require(sum(stage["executor_fee_kopecks"] for stage in stages) == fee * 100, "Вознаграждения этапов должны совпадать с итогом")
    elif stage_mode not in {"single", "fifty_fifty", "auto"}:
        require(False, "Неизвестный режим оплаты")
    return values, price, fee, title, description, requisites, customer_due, executor_due, stages, stage_mode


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
    require_acceptance = bool(values.get("requireAcceptance", True))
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
        require_acceptance=require_acceptance,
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
    quote_line = (
        f"Цена: {price} ₽. Проверьте график платежей и нажмите «Принять цену»."
        if require_acceptance else
        f"Согласована цена: {price} ₽. К оплате сейчас {app.amount_due()} ₽."
    )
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


async def flush_outbox(st, app, bot=None):
    async with _outbox_locks.setdefault(app.id, asyncio.Lock()):
        await _flush_outbox(st, app, bot)


async def _flush_outbox(st, app, bot=None):
    from bot.webapp_api import _with_bot
    from bot.customer_payment_webapp import customer_quote_notify_kb
    for event in app.manager_panel.get("outbox", []):
        if not event.get("pending"):
            continue
        async def send(bot):
            if event["kind"] == "quote":
                hint = (
                    "Проверьте цену и график платежей и нажмите «Принять цену»."
                    if app.status == "quote_sent"
                    else f"К оплате {app.amount_due()} ₽. После перевода приложите чек."
                )
                if not event.get("unread_recorded"):
                    st.bump_customer_unread(app.id)
                    event["unread_recorded"] = True
                    st.save()
                from bot.formatting import escape_html
                body = (
                    f"<b>Условия и оплата заявки {escape_html(app.customer_number or app.id[:8])}</b>\n"
                    f"{escape_html(app.topic or 'Работа')}\n\n"
                    f"Стоимость работы — {app.price_rub} ₽\n"
                    f"Текущий платёж — {app.amount_due()} ₽\n\n"
                    "Откройте экран оплаты, проверьте условия и график. "
                    "После перевода по реквизитам приложите чек и отправьте его на проверку.\n"
                    "Вернуться к платежу можно через кнопку «Оплата» в меню бота."
                )
                from bot.customer_payment_webapp import upsert_customer_payment_notice
                await upsert_customer_payment_notice(
                    bot, app, body,
                    reply_markup=customer_quote_notify_kb(app.id, accept_quote=app.status == "quote_sent"),
                )
                st.save()
            else:
                from bot.formatting import escape_html
                if event["kind"] == "receipt":
                    await bot.send_document(event["recipient"], event["receipt"]["file_id"], caption=escape_html(event["text"]))
                else:
                    await bot.send_message(event["recipient"], escape_html(event["text"]))
        try:
            if bot is None:
                await _with_bot(send)
            else:
                await send(bot)
        except Exception as exc:
            import logging
            from bot.crm_outbox import outbox_delivery_failed

            logging.getLogger(__name__).exception("Manager panel notification pending for %s", app.id)
            outbox_delivery_failed(app, event, str(exc))
            continue
        from bot.crm_outbox import outbox_delivery_finished

        outbox_delivery_finished(app, event)
        st.save()


async def payment_verify(st, app, user, payload):
    from bot.manager_finance_service import verify_manager_payment

    await verify_manager_payment(st, app, user, payload)


async def payment_reject(st, app, user, payload):
    from bot.manager_finance_service import reject_manager_payment

    await reject_manager_payment(st, app, user, payload)


async def material_update(st, app, user, payload):
    file_id = payload.get("fileId")
    catalog = panel.file_catalog(st, app)
    require(file_id in catalog and catalog[file_id]["category"] == "material", "Материал не найден", 404)
    require(app.status not in ("closed", "cancelled"), "Заявка завершена", 409)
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
    from bot.webapp_api import _with_bot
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


COMMANDS = {
    "request.claim": claim, "request.transfer": transfer, "note.create": note, "message.send": message_send,
    "quote.save_draft": quote_draft, "order.create": quote, "order.update_terms": quote,
    "order.send_requisites": send_requisites, "request.materials": request_materials,
    "payment.extend": payment_extend,
    "payment.verify": payment_verify, "payment.reject": payment_reject,
    "material.update": material_update, "conversation.read": conversation_read,
    "conversation.mark_unread": conversation_unread, "assignment.reject": assignment_reject,
}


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
    require(app.status not in {"closed", "cancelled"}, "Заявка завершена", 409)
    require(settings.webapp_public_url.startswith("https://"), "Задайте HTTPS-адрес панели в WEBAPP_PUBLIC_URL", 409)
    app.manager_panel["share_token"] = secrets.token_urlsafe(32)
    app.manager_panel["share_expires_at"] = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()


async def extend_material_link(st, app, user, payload):
    from datetime import timedelta
    require(app.status not in {"closed", "cancelled"}, "Заявка завершена", 409)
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


COMMANDS.update({
    "material.select_approved": material_select_approved,
    "material.restore": material_restore,
    "materials.create_link": create_material_link,
    "materials.extend_link": extend_material_link,
    "materials.revoke_link": revoke_material_link,
    "materials.send_link": send_material_link,
    "payment.resend": payment_resend,
})
