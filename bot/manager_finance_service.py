"""Unified payment verification and customer delivery (CRM-08)."""
from __future__ import annotations

from fastapi import HTTPException

from bot import manager_panel as panel
from bot.manager_delivery_service import manifest_record_file, validate_delivery_catalog_ids
from bot.manager_panel_commands import order_for, require
from bot.payment_verify_contract import validate_manager_payment_confirm
from bot.storage import utc_now_iso

_PAYMENT_MUTATION_ERRORS: dict[str, tuple[int, str]] = {
    "NOT_FOUND": (404, "Заявка не найдена"),
    "BAD_STATUS": (400, "Сейчас нельзя выполнить операцию с оплатой"),
    "NO_TASK": (400, "Нет ожидающей проверки оплаты"),
    "NO_RECEIPT": (400, "Клиент не приложил чек"),
}


def _payment_mutation_http(error: str | None, *, fallback: str) -> HTTPException:
    if error and error in _PAYMENT_MUTATION_ERRORS:
        status, detail = _PAYMENT_MUTATION_ERRORS[error]
        return HTTPException(status, detail)
    return HTTPException(409, error or fallback)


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
            raise _payment_mutation_http(error, fallback="Подтверждение оплаты недоступно")

    await _with_bot(run)


async def reject_manager_payment(st, app, user, payload: dict):
    from bot.payment_verify_contract import validate_manager_payment_reject

    reason = validate_manager_payment_reject(app, payload)
    from bot.bot_client import with_bot as _with_bot
    from bot.webapp_manager_actions import reject_payment

    async def run(bot):
        updated, error = await reject_payment(bot, app, manager_id=user.telegram_id, note=reason)
        if not updated:
            raise _payment_mutation_http(error, fallback="Отклонение оплаты недоступно")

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
        require(key, "Файл не найден", 404)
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
    manifest = submission.get("delivery")
    if manifest:
        require(not manifest.get("completed"), "Комплект уже выдан", 409)
        manifest_ids = list(manifest.get("ids") or [])
        for key in ids:
            if key not in manifest_ids:
                manifest_ids.append(key)
        manifest["ids"] = manifest_ids
        manifest["resultIds"] = [key for key in manifest_ids if catalog[key]["category"] == "result"]
        require(set(ids) <= set(manifest["ids"]), "Файл не входит в комплект выдачи", 409)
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

    async def send(bot):
        for key in ids:
            item_state = manifest.setdefault("items", {}).get(key, {}).get("state")
            if key in manifest["sent"] or item_state == "sent":
                continue
            panel.accessible(st, app, user.telegram_id)
            require(
                order.status == "quality_accepted"
                and not any(item.get("status") == "open" for item in order.disputes),
                "Выдача приостановлена",
                409,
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
                require(False, "Файл не доставлен. Повторите выдачу для оставшихся файлов", 502)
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
            require(updated, error or "Не удалось завершить выдачу", 409)
            manifest["completed"] = True
            st.save()
            await send_acceptance_notice(bot, order, st)

    await _with_bot(send)


class LegacyActor:
    """Minimal actor for shared delivery from legacy REST routes."""

    def __init__(self, telegram_id: int):
        self.telegram_id = telegram_id