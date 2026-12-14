"""Unified payment verification and customer delivery (CRM-08)."""
from __future__ import annotations

from bot.domain_errors import DomainError, ErrorCode

from bot import manager_panel as panel
from bot.manager_delivery_service import manifest_record_file, validate_delivery_catalog_ids
from bot.domain_validators import require
from bot.payment_verify_contract import validate_manager_payment_confirm
from bot.storage import utc_now_iso

_PAYMENT_MUTATION_ERRORS: dict[str, tuple[ErrorCode, str]] = {
    "NOT_FOUND": (ErrorCode.NOT_FOUND, "Заявка не найдена"),
    "BAD_STATUS": (ErrorCode.BAD_REQUEST, "Сейчас нельзя выполнить операцию с оплатой"),
    "NO_TASK": (ErrorCode.BAD_REQUEST, "Нет ожидающей проверки оплаты"),
    "NO_RECEIPT": (ErrorCode.BAD_REQUEST, "Клиент не приложил чек"),
}


def _payment_mutation_error(error: str | None, *, fallback: str) -> DomainError:
    if error and error in _PAYMENT_MUTATION_ERRORS:
        status, detail = _PAYMENT_MUTATION_ERRORS[error]
        return DomainError(status, detail)
    return DomainError(ErrorCode.CONFLICT, error or fallback)


def payment_payload_for_telegram_confirm(app) -> dict:
    """Manager explicitly confirmed in Telegram after reviewing receipt."""
    return {
        "receiptVersion": app.payment_receipt_version,
        "actualAmount": app.amount_due(),
        "bankConfirmed": True,
    }


async def verify_manager_payment(st, app, user, payload: dict):
    actual_amount = validate_manager_payment_confirm(app, payload)
    from bot.bot_client import with_bot as _with_bot
    from bot.webapp_manager_actions import confirm_payment

    async def run(bot):
        updated, error = await confirm_payment(
            bot,
            app,
            manager_id=user.telegram_id,
            actual_amount=actual_amount,
            comment=str(payload.get("managerComment") or ""),
        )
        if not updated:
            raise _payment_mutation_error(error, fallback="Подтверждение оплаты недоступно")

    await _with_bot(run)


async def reject_manager_payment(st, app, user, payload: dict):
    from bot.payment_verify_contract import validate_manager_payment_reject

    reason = validate_manager_payment_reject(app, payload)
    from bot.bot_client import with_bot as _with_bot
    from bot.webapp_manager_actions import reject_payment

    async def run(bot):
        updated, error = await reject_payment(bot, app, manager_id=user.telegram_id, note=reason)
        if not updated:
            raise _payment_mutation_error(error, fallback="Отклонение оплаты недоступно")

    await _with_bot(run)


def catalog_ids_for_submission_indices(st, app, submission: dict, indices: list[int]) -> list[str]:
    catalog = panel.file_catalog(st, app)
    submission_files = {}
    for file_id, item in catalog.items():
        if item.get("submission_id") == submission["id"]:
            submission_files.setdefault(item.get("index"), file_id)
    ids: list[str] = []
    for index in indices:
        key = submission_files.get(index)
        require(key, "Файл не найден", ErrorCode.NOT_FOUND)
        ids.append(key)
    return ids


async def dispatch_delivery_manifest(
    st,
    app,
    user,
    order,
    submission: dict,
    ids: list[str],
    *,
    note: str = "",
    require_executor_indices: bool = True,
    advance_on_complete: bool = True,
):
    """Send an approved file set to the customer; shared by panel command and legacy API."""
    from bot.bot_client import with_bot as _with_bot
    from bot.catalog_file_bytes import download_catalog_item_bytes
    from bot.customer_acceptance import send_acceptance_notice
    from bot.manager_chat import deliver_attachment_to_customer

    catalog = panel.file_catalog(st, app)
    validate_delivery_catalog_ids(app, catalog, submission, ids, require_executor_indices=require_executor_indices)
    manifest = _delivery_manifest(st, submission, catalog, ids, note)

    async def send(bot):
        for key in ids:
            item_state = manifest.setdefault("items", {}).get(key, {}).get("state")
            if key in manifest["sent"] or item_state == "sent":
                continue
            require(panel.owner(st, app) == user.telegram_id, "Заявка недоступна этому менеджеру", ErrorCode.FORBIDDEN)
            require(
                order.status == "quality_accepted"
                and not any(item.get("status") == "open" for item in order.disputes),
                "Выдача приостановлена",
                ErrorCode.CONFLICT,
            )
            item = catalog[key]
            manifest.setdefault("items", {})[key] = {"state": "sending", "at": utc_now_iso()}
            st.save()
            raw, mime, filename = await download_catalog_item_bytes(bot, app, item)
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
                require(False, "Файл не доставлен. Повторите выдачу для оставшихся файлов", ErrorCode.DELIVERY_FAILED)
            manifest["sent"].append(key)
            manifest["items"][key] = {"state": "sent", "at": utc_now_iso()}
            manifest_record_file(manifest, key, item)
            if item["category"] == "result":
                delivered = set(submission.get("customer_delivered_indices", []))
                delivered.add(item["index"])
                submission["customer_delivered_indices"] = sorted(delivered)
            st.save()
        if advance_on_complete:
            updated, error = st.advance_order(order.id, action="deliver_accepted")
            require(updated, error or "Не удалось завершить выдачу", ErrorCode.CONFLICT)
            manifest["completed"] = True
            st.save()
            await send_acceptance_notice(bot, order, st)

    await _with_bot(send)


class LegacyActor:
    """Minimal actor for shared delivery from legacy REST routes."""

    def __init__(self, telegram_id: int):
        self.telegram_id = telegram_id

def _delivery_manifest(st, submission, catalog, ids, note):
    manifest = submission.get("delivery")
    if manifest:
        require(not manifest.get("completed"), "Комплект уже выдан", ErrorCode.CONFLICT)
        manifest_ids = list(manifest.get("ids") or [])
        for key in ids:
            if key not in manifest_ids:
                manifest_ids.append(key)
        manifest["ids"] = manifest_ids
        manifest["resultIds"] = [key for key in manifest_ids if catalog[key]["category"] == "result"]
        require(set(ids) <= set(manifest["ids"]), "Файл не входит в комплект выдачи", ErrorCode.CONFLICT)
    else:
        manifest = {
            "ids": ids,
            "resultIds": [key for key in ids if catalog[key]["category"] == "result"],
            "note": str(note or "")[:4000],
            "sent": [],
            "items": {},
            "time": utc_now_iso(),
        }
        submission["delivery"] = manifest
        st.save()

    return manifest


def _payment_application(st, app_id, manager_id):
    app = st.applications.get(app_id) or st.find_by_id_prefix(app_id[:8])
    require(app, "Заявка не найдена", ErrorCode.NOT_FOUND)
    allowed, reason = st.manager_may_act_on_application(app.id, manager_id)
    require(allowed, reason, ErrorCode.FORBIDDEN)
    return app


async def confirm_application_payment(st, app_id, body, user):
    from bot.app_locks import application_lock
    from bot.manager_presenters import application_item

    app = _payment_application(st, app_id, user.telegram_id)
    async with application_lock(app.id):
        app = _payment_application(st, app_id, user.telegram_id)
        payload = {
            "receiptVersion": body.receipt_version or app.payment_receipt_version,
            "actualAmount": body.actual_amount,
            "bankConfirmed": body.bank_confirmed,
            "managerComment": body.manager_comment,
        }
        await verify_manager_payment(st, app, user, payload)
        updated = st.applications[app.id]
        order = st.order_for_application(updated.id)
        return {
            "application": application_item(st, updated, manager_telegram_id=user.telegram_id),
            "order_id": order.id if order else None,
            "status": updated.status,
        }


async def reject_application_payment(st, app_id, body, user):
    from bot.app_locks import application_lock
    from bot.manager_presenters import application_item

    app = _payment_application(st, app_id, user.telegram_id)
    async with application_lock(app.id):
        app = _payment_application(st, app_id, user.telegram_id)
        await reject_manager_payment(st, app, user, {
            "receiptVersion": body.receipt_version or app.payment_receipt_version,
            "reason": body.note.strip(),
        })
        updated = st.applications[app.id]
        return {"application": application_item(st, updated, manager_telegram_id=user.telegram_id)}
