"""File review, delivery and settlements for the manager workspace."""
from uuid import uuid4

from bot import manager_panel as panel
from bot.manager_panel_commands import integer, order_for, require, text_value
from bot.storage import utc_now_iso


def current_submission(st, app, payload):
    order = order_for(st, app)
    submissions = st.submissions_for_order(order.id)
    submission = submissions[-1] if submissions else None
    require(submission and submission["id"] == payload.get("submissionId"), "Откройте последнюю версию результата", 409)
    require(submission.get("stage", 0) == app.current_stage, "Этот этап уже завершён", 409)
    return order, submission


def reviews_for(submission, payload):
    reviews = payload.get("files")
    require(isinstance(reviews, list) and len(reviews) == len(submission["files"]), "Проверьте каждый файл")
    result = {}
    for index, review in enumerate(reviews):
        require(isinstance(review, dict), "Некорректное решение по файлу")
        state = review.get("state")
        note = str(review.get("note", "")).strip()
        require(state in {"new", "approved", "fix", "omit"} and len(note) <= 4000, "Некорректное решение по файлу")
        require(state != "fix" or note, "Укажите замечание к файлу на доработку")
        result[str(index)] = {"state": state, "note": note, "chosen": state == "approved" and bool(review.get("chosen", True))}
    return result


async def result_review(st, app, user, payload):
    order, submission = current_submission(st, app, payload)
    require(order.status == "quality_review" and submission["status"] == "review", "Проверка уже завершена", 409)
    reviews = reviews_for(submission, payload)
    decision = payload.get("decision")
    require(decision in {"accept", "revise", "draft"}, "Неизвестное решение")
    feedback = str(payload.get("feedback", "")).strip()
    require(len(feedback) <= 4000, "Комментарий слишком длинный")
    comments = [feedback] + [f'{submission["files"][int(index)].get("name", "Файл")}: {review["note"]}' for index, review in reviews.items() if review["note"]]
    comment = "\n".join(text for text in comments if text)
    if decision == "accept":
        states = {item["state"] for item in reviews.values()}
        require("approved" in states and not states.intersection({"new", "fix"}), "Проверьте все файлы и устраните замечания")
    if decision == "revise":
        require(comment, "Укажите причину доработки")
    submission["file_reviews"] = reviews
    submission["review_comment"] = feedback
    if decision != "draft":
        updated, error = st.review_executor_work(order.id, user.telegram_id, decision, comment)
        require(updated, error or "Решение недоступно", 409)
    st.save()


async def result_deliver(st, app, user, payload):
    from bot.webapp_api import _with_bot
    from bot.webapp_files import download_telegram_file
    from bot.manager_chat import deliver_attachment_to_customer
    from bot.customer_acceptance import send_acceptance_notice

    order, submission = current_submission(st, app, payload)
    require(order.status == "quality_accepted" and submission["status"] == "accepted" and app.status == "in_progress", "Выдача доступна после приёмки менеджером и оплаты", 409)
    require(not any(item.get("status") == "open" for item in order.disputes), "Выдача приостановлена на время спора", 409)
    ids = payload.get("fileIds")
    require(isinstance(ids, list) and 1 <= len(ids) <= 30 and len(set(ids)) == len(ids), "Выберите файлы для выдачи")
    from bot.manager_delivery_service import manifest_record_file, validate_delivery_catalog_ids

    catalog = panel.file_catalog(st, app)
    validate_delivery_catalog_ids(app, catalog, submission, ids, require_executor_indices=True)
    manifest = submission.get("delivery")
    if manifest:
        require(manifest["ids"] == ids, "Продолжите доставку сохранённого комплекта", 409)
    else:
        manifest = {
            "ids": ids,
            "resultIds": [key for key in ids if catalog[key]["category"] == "result"],
            "note": str(payload.get("note", ""))[:4000],
            "sent": [],
            "items": {},
            "time": utc_now_iso(),
        }
        submission["delivery"] = manifest
        st.save()

    async def send(bot):
        for key in ids:
            item_state = manifest.setdefault("items", {}).get(key, {}).get("state")
            if key in manifest["sent"] or item_state == "sent":
                continue
            panel.accessible(st, app, user.telegram_id)
            require(order.status == "quality_accepted" and not any(item.get("status") == "open" for item in order.disputes), "Выдача приостановлена", 409)
            item = catalog[key]
            manifest.setdefault("items", {})[key] = {"state": "sending", "at": utc_now_iso()}
            st.save()
            raw, mime, filename = await download_telegram_file(bot, item["file_id"])
            ok, _ = await deliver_attachment_to_customer(
                bot,
                application_id=app.id,
                customer_id=app.customer_telegram_id,
                manager_id=user.telegram_id,
                file_bytes=raw,
                filename=item.get("name") or filename,
                mime=mime,
                caption=manifest["note"] if not manifest["sent"] else "",
            )
            if not ok:
                manifest["items"][key] = {"state": "failed", "at": utc_now_iso()}
                st.save()
                require(False, "Файл не доставлен. Повторите выдачу для оставшихся файлов", 502)
            manifest["sent"].append(key)
            manifest["items"][key] = {"state": "sent", "at": utc_now_iso()}
            manifest_record_file(manifest, key, item)
            if item["category"] == "result":
                delivered = set(submission.get("customer_delivered_indices", []))
                delivered.add(item["index"])
                submission["customer_delivered_indices"] = sorted(delivered)
            st.save()
        updated, error = st.advance_order(order.id, action="deliver_accepted")
        require(updated, error or "Не удалось завершить выдачу", 409)
        manifest["completed"] = True
        st.save()
        await send_acceptance_notice(bot, order, st)
    await _with_bot(send)


async def payout_confirm(st, app, user, payload):
    order = order_for(st, app)
    payout = next((item for item in st.executor_payouts if item.get("order_id") == order.id and item["id"] == payload.get("payoutId")), None)
    require(payout and payout.get("status") == "requisites_confirmed", "Дождитесь подтверждения реквизитов исполнителем", 409)
    require(payload.get("requisitesVersion") == payout.get("requisites_version"), "Реквизиты изменились. Проверьте их повторно", 409)
    file_ids = payload.get("fileIds", [])
    catalog = panel.file_catalog(st, app)
    require(isinstance(file_ids, list) and 1 <= len(file_ids) <= 5, "Приложите от 1 до 5 чеков перевода")
    receipts = []
    for file_id in file_ids:
        receipt = catalog.get(file_id, {})
        require(receipt.get("category") == "payout", "Приложите чек перевода")
        bound = receipt.get("payout_id")
        require(not bound or bound == payout["id"], "Чек привязан к другой выплате", 409)
        receipts.append({"kind": receipt["kind"], "file_id": receipt["file_id"], "name": receipt["name"], "catalog_id": file_id})
    payout["receipts"] = receipts
    payout["receipt"] = receipts[0]
    updated, error = st.complete_executor_payout(order.id, user.telegram_id, payout_id=payout["id"])
    if not updated:
        payout.pop("receipt", None)
        require(False, error or "Выплата недоступна", 409)
    st.save()
    from bot.executor_payout import send_receipt
    from bot.webapp_api import _with_bot
    try:
        await _with_bot(lambda bot: send_receipt(bot, order, payout))
    except Exception:
        # The saved receipt is retried by the notification worker.
        pass


async def cancel_order(st, app, user, payload):
    reason = text_value(payload, "reason", "причину отмены", limit=1000)
    order = st.order_for_application(app.id)
    if not order:
        require(app.status in {"awaiting_price", "awaiting_payment"}, "Отмена недоступна", 409)
        updated, error = st.terminalize_application(app.id, status="cancelled")
    else:
        amount = integer(payload.get("amount"), "сумму возврата")
        paid = sum(stage["amount_rub"] for stage in app.payment_stages if stage.get("paid_at")) if app.payment_stages else app.price_rub
        require(amount <= (paid or 0), "Возврат превышает полученную оплату")
        updated, error = st.cancel_paid_order(order.id, user.telegram_id, reason=reason, refund_rub=amount)
    require(updated, error or "Отмена недоступна", 409)
    panel.audit(app, user.telegram_id, reason)


async def refund_confirm(st, app, user, payload):
    order = order_for(st, app)
    require(order.status == "refund_pending" and order.refund, "Возврат недоступен", 409)
    file_id = payload.get("fileId")
    item = panel.file_catalog(st, app).get(file_id, {})
    require(item.get("category") == "refund", "Приложите чек возврата")
    bound = item.get("refund_id") or item.get("order_id")
    if bound and bound not in {order.id, (order.refund or {}).get("id")}:
        require(False, "Чек привязан к другой операции", 409)
    order.refund["receipt"] = {"file_id": item["file_id"], "kind": item["kind"], "name": item["name"]}
    updated, error = st.complete_refund(order.id, user.telegram_id, str(payload.get("note", "")))
    require(updated, error or "Возврат недоступен", 409)
    app.manager_panel.setdefault("outbox", []).append({"id": uuid4().hex, "kind": "receipt", "recipient": app.customer_telegram_id, "receipt": order.refund["receipt"], "text": f'Возврат {order.refund["amount_rub"]} ₽ по заявке {app.id[:8]} выполнен.', "pending": True})
    st.save()


COMMANDS = {
    "result.review": result_review,
    "result.deliver": result_deliver,
    "payout.confirm": payout_confirm,
    "order.cancel": cancel_order,
    "refund.confirm": refund_confirm,
}


async def dispute_resolve(st, app, user, payload):
    from bot.customer_disputes import resolve_dispute
    order = order_for(st, app)
    dispute = next((item for item in order.disputes if item.get("id") == payload.get("disputeId") and item.get("status") == "open"), None)
    require(dispute is not None, "Спор уже закрыт или не найден", 409)
    decision = text_value(payload, "decision", "решение по спору", limit=2000)
    require(len(decision) >= 5, "Опишите решение подробнее")
    require(resolve_dispute(order, dispute, user.telegram_id), "Спор уже закрыт", 409)


async def cancellation_decline(st, app, user, payload):
    order = order_for(st, app)
    reason = text_value(payload, "reason", "причину отказа", limit=500)
    updated, error = st.decline_cancel_request(order.id, user.telegram_id, reason)
    require(updated, error or "Запрос уже обработан", 409)


COMMANDS.update({
    "dispute.resolve": dispute_resolve,
    "cancellation.decline": cancellation_decline,
})


async def order_deadline(st, app, user, payload):
    from bot.manager_panel_commands import date_value
    from bot.webapp_api import OrderDeadlineIn, set_order_deadline
    order = order_for(st, app)
    value = date_value(payload.get("deadline"), "срок исполнителя")
    if app.payment_stages:
        stage = app.payment_stages[app.current_stage]
        customer_due = stage.get("customer_deadline") or app.customer_deadline_at
    else:
        customer_due = app.customer_deadline_at
    require(not customer_due or value <= customer_due, "Срок исполнителя не может быть позже срока заказчика")
    await set_order_deadline(order.id, OrderDeadlineIn(deadline_at=value), user)
    if app.payment_stages:
        app.payment_stages[app.current_stage]["executor_deadline"] = value
        st.save()


async def order_resume(st, app, user, payload):
    from bot.webapp_api import resume_order_executor
    order = order_for(st, app)
    await resume_order_executor(order.id, user)


async def offers_resend(st, app, user, payload):
    from bot.executor_offers import notify_pending_offers
    from bot.webapp_api import _with_bot
    order = order_for(st, app)
    offers, error = st.resend_offers(order.id, user.telegram_id)
    require(offers, error or "Нет доступных исполнителей", 409)
    try:
        await _with_bot(lambda bot: notify_pending_offers(bot, offers))
    except Exception:
        pass


async def forum_open(st, app, user, payload):
    from bot.webapp_api import post_forum_open
    await post_forum_open(app.id, user)


async def acceptance_seen(st, app, user, payload):
    from bot.webapp_api import acknowledge_executor_acceptance
    order = order_for(st, app)
    await acknowledge_executor_acceptance(order.id, user)


COMMANDS.update({
    "order.deadline": order_deadline,
    "order.resume": order_resume,
    "offers.resend": offers_resend,
    "forum.open": forum_open,
    "acceptance.seen": acceptance_seen,
})
