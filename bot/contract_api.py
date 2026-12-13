"""Doc 11 public API contract (``/api/v1``).

The handlers are thin adapters over existing domain services.  They use the same
store, payment schedule, matching, audit and payout modules as the Telegram bot
and the manager Mini App.
"""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from bot.storage import store, utc_now_iso
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/v1")

_PENDING_UPLOADS: dict[str, dict[str, Any]] = {}
_MAX_RECEIPT_BYTES = 20 * 1024 * 1024
_ADMINISTRATION_ROLES = frozenset({"administrator", "superuser"})
_ACTIVE_API_REQUEST: ContextVar[Request | None] = ContextVar(
    "contract_api_request", default=None
)


def envelope(data: Any = None, error: Any = None) -> dict[str, Any]:
    return {"success": error is None, "data": data, "error": error}


async def api_actor(request: Request) -> WebAppUser:
    _ACTIVE_API_REQUEST.set(request)
    from bot.webapp_auth import init_data_from_request as _init_data_from_request
    from bot.webapp_auth import (
        dev_admin_from_headers,
        dev_customer_from_headers,
        dev_user_from_headers,
        parse_init_data,
    )

    headers = dict(request.headers)
    for resolver in (dev_admin_from_headers, dev_user_from_headers, dev_customer_from_headers):
        dev = resolver(headers)
        if dev:
            return dev
    init_data = _init_data_from_request(request)
    if not init_data:
        raise HTTPException(401, "Нет данных авторизации Telegram")
    user = parse_init_data(init_data)
    if not user:
        raise HTTPException(401, "initData не прошёл проверку")
    return user


def _role(user: WebAppUser) -> str:
    from bot.webapp_auth import is_administration, is_customer, is_executor, is_manager

    if is_administration(user.telegram_id):
        return store.get_role(user.telegram_id) or "administrator"
    if is_manager(user.telegram_id):
        return "manager"
    if is_executor(user.telegram_id):
        return "executor"
    if is_customer(user.telegram_id):
        return "customer"
    return ""


def require_role(user: WebAppUser, *roles: str) -> str:
    role = _role(user)
    if role not in roles:
        raise HTTPException(403, "Недостаточно прав для выполнения операции")
    return role


def find_app(identifier: str):
    app = store.applications.get(identifier)
    if app:
        return app
    for row in store.applications.values():
        if row.customer_number == identifier or row.id.startswith(identifier):
            return row
    order = find_order(identifier)
    if order:
        return store.applications.get(order.application_id)
    return None


def find_order(identifier: str):
    order = store.orders.get(identifier)
    if order:
        return order
    for row in store.orders.values():
        if row.number == identifier or row.id.startswith(identifier):
            return row
    return None


def find_payment(identifier: str):
    raw = identifier
    code = ""
    if ":" in raw:
        raw, code = raw.rsplit(":", 1)
    order = find_order(raw)
    app = find_app(raw)
    if app is None and order is not None:
        app = store.applications.get(order.application_id)
    if app is None:
        raise HTTPException(404, "Платёж не найден")
    schedule = app.payment_schedule or app.payment_stages
    if not schedule:
        raise HTTPException(404, "График платежей не найден")
    if code:
        stage = next(
            (
                row for row in schedule
                if str(row.get("payment_code")) == code
                or str(row.get("id")) == code
                or str(row.get("sequence")) == code
            ),
            None,
        )
        if not stage:
            raise HTTPException(404, "Платёж не найден")
        index = schedule.index(stage)
        return app, order, index, stage
    return app, order, min(max(0, app.current_stage), len(schedule) - 1), schedule[
        min(max(0, app.current_stage), len(schedule) - 1)
    ]


def _remember_idempotency_guard(kind: str, entity_id: str) -> None:
    request = _ACTIVE_API_REQUEST.get()
    if request is None:
        return
    guards = getattr(request.state, "idempotency_guards", None)
    if guards is None:
        guards = []
        request.state.idempotency_guards = guards
    marker = (kind, str(entity_id))
    if marker not in guards:
        guards.append(marker)


def revalidate_idempotency_guards(
    user: WebAppUser, role: str, guards: object
) -> str | None:
    """Repeat manager responsibility checks before replaying a cached response."""
    if role in _ADMINISTRATION_ROLES:
        return None
    rows = guards if isinstance(guards, (list, tuple, set)) else ()
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            continue
        kind, entity_id = str(row[0]), str(row[1])
        if kind == "application":
            ok, tip = store.manager_may_act_on_application(entity_id, user.telegram_id)
        elif kind == "order":
            ok, tip = store.manager_may_act_on_order(entity_id, user.telegram_id)
        else:
            continue
        if not ok:
            return tip or "Доступ к объекту операции изменился"
    return None


def require_application_manager(app, user: WebAppUser) -> None:
    """Managers change only their applications; administration may intervene."""
    if _role(user) in _ADMINISTRATION_ROLES:
        return
    ok, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok:
        raise HTTPException(403, tip)
    _remember_idempotency_guard("application", app.id)


def require_order_manager(order, user: WebAppUser) -> None:
    """Managers change only their orders; administration may intervene."""
    if _role(user) in _ADMINISTRATION_ROLES:
        return
    ok, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not ok:
        raise HTTPException(403, tip)
    _remember_idempotency_guard("order", order.id)


def payment_receipt_uploads(app) -> dict[str, dict[str, Any]]:
    """Persisted uploads survive restarts and are shared through store.json."""
    uploads = getattr(app, "payment_receipt_uploads", None)
    if not isinstance(uploads, dict):
        uploads = {}
        app.payment_receipt_uploads = uploads
    return uploads


def prune_payment_receipt_uploads(app) -> None:
    uploads = payment_receipt_uploads(app)
    now = datetime.now(timezone.utc)
    for receipt_id, row in list(uploads.items()):
        if row.get("receipt"):
            continue
        try:
            expired = datetime.fromisoformat(str(row.get("expires_at"))) < now
        except (TypeError, ValueError):
            expired = True
        if expired:
            uploads.pop(receipt_id, None)


def require_current_payment(app, index: int) -> None:
    schedule = app.payment_schedule or app.payment_stages
    current = min(max(0, app.current_stage), len(schedule) - 1) if schedule else 0
    if int(index) != current:
        stage = schedule[index] if schedule and 0 <= int(index) < len(schedule) else {}
        code = stage.get("payment_code") or f"П{int(index) + 1}"
        raise HTTPException(
            409,
            f"Платёж {code} ещё не ожидает подтверждения: сначала завершите текущий этап",
        )


async def store_uploaded_receipt(
    *,
    raw: bytes,
    filename: str,
    mime: str,
    scope_id: str,
    actor_id: int,
    idempotency_key: str,
    source: str,
) -> dict[str, Any]:
    """Persist an uploaded receipt and return a real Telegram/UFS file reference."""
    from bot.file_service_client import ufs_enabled

    if ufs_enabled():
        from bot.ufs_file_ref import ufs_file_id
        from bot.ufs_upload import mirror_to_ufs_or_fail

        version_id = await mirror_to_ufs_or_fail(
            scope_id=scope_id,
            actor_id=actor_id,
            name=filename,
            raw=raw,
            idempotency_key=idempotency_key,
            source=source,
        )
        return {
            "file_id": ufs_file_id(version_id),
            "kind": "document",
            "name": filename,
            "size": len(raw),
            "mime": mime,
            "at": utc_now_iso(),
            "ufs_version_id": version_id,
        }
    from bot.payment_receipt_upload import store_receipt_in_telegram
    from bot.bot_client import with_bot as _with_bot

    async def upload(bot):
        return await store_receipt_in_telegram(
            bot, actor_id, raw, filename, as_photo=False
        )

    file_id, kind = await _with_bot(upload)
    return {
        "file_id": file_id,
        "kind": kind,
        "name": filename,
        "size": len(raw),
        "mime": mime,
        "at": utc_now_iso(),
    }


def app_payload(app) -> dict[str, Any]:
    from bot.customer_payment_view import customer_payment_payload

    order = store.order_for_application(app.id)
    return {
        **customer_payment_payload(app),
        "status": app.status,
        "customer_number": app.customer_number,
        "customer_id": app.customer_telegram_id,
        "order_id": order.id if order else None,
        "order_number": getattr(order, "number", "") if order else None,
        "payment_schedule": app.payment_schedule,
    }


def order_payload(order) -> dict[str, Any]:
    app = store.applications.get(order.application_id)
    from bot.payment_schedule import due_remaining

    schedule = app.payment_schedule or app.payment_stages if app else []
    paid = sum(
        int(stage.get("confirmed_amount_rub") or 0) + int(stage.get("credited_rub") or 0)
        for stage in schedule
    )
    return {
        "id": order.id,
        "number": order.number,
        "application_id": order.application_id,
        "customer_id": order.customer_telegram_id,
        "executor_id": order.executor_telegram_id,
        "status": order.status,
        "total_amount": (app.price_rub or 0) * 100 if app else 0,
        "paid_amount": paid * 100,
        "currency": "RUB",
        "deadline": order.deadline_at,
        "payments_total": len(schedule),
        "payments_confirmed": sum(1 for stage in schedule if due_remaining(stage) == 0),
    }


class ApplicationCreateIn(BaseModel):
    work_type_code: str = Field(default="coursework", max_length=50)
    work_type_name: str = Field(default="", max_length=300)
    topic: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=12000)
    discipline: str = Field(default="", max_length=200)
    parts_count: int = Field(default=0, ge=0, le=30)


class QuoteRequestIn(BaseModel):
    price_rub: int | None = Field(default=None, gt=0, le=50_000_000)
    service_fee_rub: int = Field(default=0, ge=0)
    executor_payout_rub: int = Field(default=0, ge=0)
    payment_requisites: str = Field(default="", max_length=2000)
    schedule_mode: str = Field(default="auto", pattern="^(auto|single|fifty_fifty|custom)$")
    payments: list[dict[str, Any]] | None = None
    require_acceptance: bool = True
    tariff_code: str = ""


class AcceptIn(BaseModel):
    accepted: bool = True


class ScheduleIn(BaseModel):
    payments: list[dict[str, Any]] = Field(min_length=1, max_length=30)


class PaymentConfirmIn(BaseModel):
    bank_message_id: str = ""
    confirmed_amount: int = Field(gt=0)
    manager_comment: str = Field(default="", max_length=2000)


class PaymentRejectIn(BaseModel):
    reason_code: str = Field(default="NOT_FOUND", max_length=100)
    comment: str = Field(default="", max_length=2000)


class TransitionIn(BaseModel):
    action: str = Field(min_length=1, max_length=100)
    comment: str = Field(default="", max_length=2000)


class OfferRejectIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class DeliverablesIn(BaseModel):
    file_ids: list[str] = Field(min_length=1, max_length=10)
    executor_comment: str = Field(default="", max_length=2000)


class QualityCheckIn(BaseModel):
    decision: str = Field(pattern="^(accepted|revision_required)$")
    comment: str = Field(default="", max_length=4000)
    file_ids: list[str] = Field(default_factory=list, max_length=10)


class PayoutAdjustmentApiIn(BaseModel):
    kind: str = Field(pattern="^(checks|penalties|paid_edits|bonuses|compensations|adjustment)$")
    amount_rub: float
    reason: str = Field(min_length=3, max_length=1000)


class SettingIn(BaseModel):
    value: int


class RoleIn(BaseModel):
    role: str = Field(pattern="^(customer|executor|manager|administrator|superuser)$")


class UserStatusIn(BaseModel):
    status: str = Field(pattern="^(active|paused)$")
    reason: str = Field(default="", max_length=1000)


class ApplicationFileIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content_type: str = Field(default="application/octet-stream", max_length=200)
    size_bytes: int = Field(ge=1, le=50_000_000)


class ReportPaidIn(BaseModel):
    receipt_file_id: str = Field(min_length=1, max_length=200)
    comment: str = Field(default="", max_length=1000)
    payment_stage: int | None = Field(default=None, ge=0, le=30)


class RevisionIn(BaseModel):
    revision_type: str = Field(pattern="^(defect|paid_edit)$")
    description: str = Field(min_length=1, max_length=4000)
    deadline: str = Field(default="", max_length=100)


class PayoutCreateIn(BaseModel):
    executor_id: int
    order_id: str = Field(min_length=1, max_length=100)
    amount: int = Field(gt=0)
    currency: str = Field(default="RUB", max_length=3)
    reason: str = Field(default="", max_length=1000)


class PayoutConfirmIn(BaseModel):
    payment_reference: str = Field(default="", max_length=200)
    comment: str = Field(default="", max_length=2000)



@router.post("/applications", status_code=201)
async def create_application(body: ApplicationCreateIn, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    require_role(user, "customer")
    app = store.create_application(user.telegram_id)
    app.work_type_code = body.work_type_code
    app.work_type_name = body.work_type_name or body.work_type_code
    app.topic = body.topic
    app.description = body.description
    app.discipline = body.discipline
    app.parts_count = body.parts_count
    app.detailed_form = False
    submitted = store.submit_application(app.id)
    if not submitted:
        raise HTTPException(422, "Заполните обязательные поля заявки")
    return envelope(app_payload(submitted))


@router.get("/applications")
async def list_applications(
    status: str = "",
    manager_id: int | None = None,
    work_type_code: str = "",
    page: int = 1,
    page_size: int = 50,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = _role(user)
    if role == "customer":
        rows = [a for a in store.applications.values() if a.customer_telegram_id == user.telegram_id]
    elif role in {"manager", "administrator", "superuser"}:
        rows = list(store.applications.values())
    else:
        order_ids = {o.application_id for o in store.orders.values() if o.executor_telegram_id == user.telegram_id}
        rows = [a for a in store.applications.values() if a.id in order_ids]
    if status:
        rows = [row for row in rows if row.status == status]
    if work_type_code:
        rows = [row for row in rows if row.work_type_code == work_type_code]
    if manager_id is not None:
        rows = [
            row for row in rows
            if int(row.manager_panel.get("owner_id") or 0) == int(manager_id)
        ]
    rows.sort(key=lambda row: row.created_at or "", reverse=True)
    page = max(1, int(page))
    page_size = max(1, min(int(page_size), 200))
    total = len(rows)
    start = (page - 1) * page_size
    return envelope(
        {
            "applications": [app_payload(row) for row in rows[start : start + page_size]],
            "page": page,
            "page_size": page_size,
            "total": total,
        }
    )


@router.get("/applications/{application_id}")
async def get_application(application_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    app = find_app(application_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    role = _role(user)
    order = store.order_for_application(app.id)
    if role == "customer" and app.customer_telegram_id != user.telegram_id:
        raise HTTPException(403, "Заявка недоступна")
    if role == "executor" and (not order or order.executor_telegram_id != user.telegram_id):
        raise HTTPException(403, "Заявка недоступна")
    return envelope(app_payload(app))


@router.post("/applications/{application_id}/files", status_code=201)
async def create_application_file_upload(
    application_id: str,
    body: ApplicationFileIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "customer")
    app = find_app(application_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    if app.status not in {"draft", "awaiting_price", "needs_materials"}:
        raise HTTPException(409, "Добавление материалов на этом этапе недоступно")
    from bot.application_attachments import draft_attachments_limit

    if len(app.draft_attachments or []) >= draft_attachments_limit():
        raise HTTPException(409, "Достигнут лимит вложений")
    file_id = uuid4().hex
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
    _PENDING_UPLOADS[file_id] = {
        "application_id": app.id,
        "customer_id": int(user.telegram_id),
        "filename": body.filename.strip()[:200] or "materials",
        "content_type": body.content_type,
        "size_bytes": int(body.size_bytes),
        "expires_at": expires_at,
    }
    return envelope(
        {
            "file_id": file_id,
            "upload_url": f"/api/v1/applications/{app.id}/files/{file_id}",
            "expires_at": expires_at,
        }
    )


@router.put("/applications/{application_id}/files/{file_id}")
async def upload_application_file(
    application_id: str,
    file_id: str,
    file: UploadFile = File(...),
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "customer")
    app = find_app(application_id)
    pending = _PENDING_UPLOADS.pop(file_id, None)
    if not app or app.customer_telegram_id != user.telegram_id or not pending:
        raise HTTPException(404, "Загрузка не найдена")
    if pending.get("application_id") != app.id or int(pending.get("customer_id") or 0) != int(user.telegram_id):
        raise HTTPException(403, "Загрузка недоступна")
    try:
        if datetime.fromisoformat(str(pending.get("expires_at"))) < datetime.now(timezone.utc):
            raise HTTPException(410, "Срок загрузки истёк")
    except (TypeError, ValueError):
        raise HTTPException(410, "Срок загрузки истёк")
    raw = await file.read()
    if not raw:
        raise HTTPException(422, "Пустой файл")
    from bot.application_attachments import attachment_too_large

    if attachment_too_large(len(raw)) or len(raw) > int(pending.get("size_bytes") or 0):
        raise HTTPException(413, "Размер файла превышает заявленный")
    filename = str(pending.get("filename") or file.filename or "materials")[:200]
    record: dict[str, Any] = {
        "file_id": "",
        "kind": "file",
        "name": filename,
        "size": len(raw),
        "mime": pending.get("content_type") or "",
        "at": utc_now_iso(),
        "status": "accepted",
    }
    from bot.file_service_client import ufs_enabled
    from bot.ufs_file_ref import ufs_file_id
    from bot.ufs_upload import mirror_to_ufs_or_fail

    if ufs_enabled():
        version_id = await mirror_to_ufs_or_fail(
            scope_id=app.id,
            actor_id=user.telegram_id,
            name=filename,
            raw=raw,
            idempotency_key=f"application-file:{app.id}:{file_id}",
            source="customer_application",
        )
        record["file_id"] = ufs_file_id(version_id)
        record["ufs_version_id"] = version_id
    else:
        from bot.payment_receipt_upload import store_receipt_in_telegram
        from bot.bot_client import with_bot as _with_bot

        async def upload(bot):
            return await store_receipt_in_telegram(
                bot, user.telegram_id, raw, filename, as_photo=False
            )

        telegram_file_id, kind = await _with_bot(upload)
        record["file_id"] = telegram_file_id
        record["kind"] = kind
    app.draft_attachments.append(record)
    from bot.audit import record_file_access

    record_file_access(
        store,
        actor_id=user.telegram_id,
        actor_role="customer",
        file_id=record["file_id"],
        application_id=app.id,
        action="upload",
        source="api",
    )
    store.save()
    return envelope(
        {
            "file_id": record["file_id"],
            "name": filename,
            "size": len(raw),
            "application_id": app.id,
        }
    )


@router.post("/applications/{application_id}/quote")
async def create_quote(
    application_id: str,
    body: QuoteRequestIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    app = find_app(application_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    from bot.manager_panel_commands import quote as manager_quote
    from bot.pricing import quote_from_tariff

    tariff = quote_from_tariff(store, body.tariff_code or app.work_type_code)
    price_value = body.price_rub or (tariff or {}).get("price_rub")
    if not price_value:
        raise HTTPException(422, "Укажите цену или настройте тариф")
    values = {
        "price": str(price_value),
        "fee": str(body.executor_payout_rub or max(0, price_value - body.service_fee_rub)),
        "orderTitle": app.topic or app.work_type_name or "Заказ",
        "orderDesc": app.description or "—",
        "req": body.payment_requisites or app.payment_requisites or "Реквизиты уточняются",
        "customerDeadline": app.customer_deadline_at or "2030-01-01T12:00",
        "executorDeadline": app.customer_deadline_at or "2030-01-01T12:00",
        "paymentComment": "",
        "stageMode": "stages" if body.schedule_mode == "custom" else body.schedule_mode,
        "stagePlan": body.payments or [],
        "requireAcceptance": body.require_acceptance,
        "tariff": tariff or {},
    }
    if body.schedule_mode == "custom" and not body.payments:
        raise HTTPException(422, "Передайте график платежей")
    if body.schedule_mode == "custom":
        plan = []
        for index, row in enumerate(body.payments or [], start=1):
            plan.append(
                {
                    "name": row.get("description") or f"Платёж {index}",
                    "result": row.get("description") or f"Платёж {index}",
                    "price": str(row.get("amount_rub") or row.get("amount") or 0),
                    "fee": str(row.get("executor_payout_rub") or 0),
                    "clientDue": row.get("due_at") or app.customer_deadline_at or "2030-01-01T12:00",
                    "execDue": row.get("due_at") or app.customer_deadline_at or "2030-01-01T12:00",
                }
            )
        values["stagePlan"] = plan
    if role == "manager" and app.status in {"awaiting_price", "quote_sent", "awaiting_requisites"}:
        store.claim_application(app.id, user.telegram_id)
    await manager_quote(store, app, user, {"values": values, "tariff": tariff or {}}, deliver=False)
    app = store.applications.get(app.id)
    return envelope(app_payload(app))


@router.post("/applications/{application_id}/quote/accept")
async def accept_quote(
    application_id: str,
    body: AcceptIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "customer")
    app = find_app(application_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    if not body.accepted:
        raise HTTPException(422, "Цена не принята")
    updated, error = store.accept_quote(app.id, user.telegram_id)
    if not updated:
        raise HTTPException(409, error or "Цена недоступна")
    return envelope(app_payload(updated))



@router.post("/applications/{application_id}/payment-schedules")
async def create_payment_schedule(
    application_id: str,
    body: ScheduleIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "manager", "administrator", "superuser")
    app = find_app(application_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    if app.status not in {"quote_sent", "awaiting_price", "needs_materials"}:
        raise HTTPException(409, "График уже зафиксирован")
    if not app.price_rub:
        raise HTTPException(409, "Сначала назначьте цену")
    updated = store.set_quoted(
        app.id,
        int(app.price_rub),
        payment_requisites=app.payment_requisites,
        payment_stages=body.payments,
        schedule_mode="custom",
        require_acceptance=True,
    )
    if not updated:
        raise HTTPException(422, "Проверьте суммы, первый платёж и число платежей")
    return envelope({"application_id": updated.id, "payment_schedule": updated.payment_schedule})


@router.post("/payments/{payment_id}/send-requisites")
async def send_requisites(payment_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    app, _order, index, stage = find_payment(payment_id)
    require_application_manager(app, user)
    require_current_payment(app, index)
    updated, error = store.send_requisites(
        app.id, user.telegram_id, actor_role=role, source="api"
    )
    if not updated:
        raise HTTPException(409, error or "Реквизиты недоступны")
    return envelope({"application_id": app.id, "payment_code": stage.get("payment_code"),
                     "amount": (app.amount_due() or 0) * 100})


@router.post("/payments/{payment_id}/receipts", status_code=201)
async def create_payment_receipt_upload(
    payment_id: str,
    body: ApplicationFileIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    """Start a real receipt upload; ``report-paid`` accepts only uploaded files."""
    require_role(user, "customer")
    app, _order, index, _stage = find_payment(payment_id)
    if app.customer_telegram_id != user.telegram_id:
        raise HTTPException(403, "Платёж недоступен")
    if app.status != "awaiting_payment":
        raise HTTPException(409, "Оплата сейчас не ожидается")
    if store.has_open_payment_verify(app.id):
        raise HTTPException(409, "Оплата уже на проверке")
    require_current_payment(app, index)
    receipt_id = uuid4().hex
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
    prune_payment_receipt_uploads(app)
    payment_receipt_uploads(app)[receipt_id] = {
        "application_id": app.id,
        "payment_index": index,
        "customer_id": int(user.telegram_id),
        "filename": body.filename.strip()[:200] or "receipt",
        "content_type": body.content_type,
        "size_bytes": int(body.size_bytes),
        "expires_at": expires_at,
        "created_at": utc_now_iso(),
    }
    store.save()
    return envelope(
        {
            "receipt_file_id": receipt_id,
            "upload_url": f"/api/v1/payments/{payment_id}/receipts/{receipt_id}",
            "expires_at": expires_at,
        }
    )


@router.put("/payments/{payment_id}/receipts/{receipt_id}")
async def upload_payment_receipt(
    payment_id: str,
    receipt_id: str,
    file: UploadFile = File(...),
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "customer")
    app, _order, index, _stage = find_payment(payment_id)
    uploads = payment_receipt_uploads(app)
    pending = uploads.get(receipt_id)
    if not pending or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Загрузка чека не найдена")
    if (
        pending.get("application_id") != app.id
        or int(pending.get("customer_id") or 0) != int(user.telegram_id)
        or int(pending.get("payment_index") or 0) != int(index)
    ):
        raise HTTPException(403, "Загрузка чека недоступна")
    filename = str(pending.get("filename") or file.filename or "receipt")[:200]
    existing = pending.get("receipt")
    if existing and existing.get("file_id"):
        return envelope(
            {
                "receipt_file_id": receipt_id,
                "application_id": app.id,
                "name": existing.get("name") or filename,
                "size": int(existing.get("size") or 0),
            }
        )
    try:
        if datetime.fromisoformat(str(pending.get("expires_at"))) < datetime.now(timezone.utc):
            raise HTTPException(410, "Срок загрузки чека истёк")
    except (TypeError, ValueError):
        raise HTTPException(410, "Срок загрузки чека истёк")
    raw = await file.read(_MAX_RECEIPT_BYTES + 1)
    if not raw:
        raise HTTPException(422, "Пустой файл чека")
    if len(raw) > _MAX_RECEIPT_BYTES or len(raw) > int(pending.get("size_bytes") or 0):
        raise HTTPException(413, "Размер чека превышает заявленный")
    record = await store_uploaded_receipt(
        raw=raw,
        filename=filename,
        mime=str(pending.get("content_type") or ""),
        scope_id=app.id,
        actor_id=user.telegram_id,
        idempotency_key=f"payment-receipt:{app.id}:{receipt_id}",
        source="customer_payment_api",
    )
    pending["receipt"] = record
    pending["uploaded_at"] = utc_now_iso()
    store.save()
    return envelope(
        {
            "receipt_file_id": receipt_id,
            "application_id": app.id,
            "name": filename,
            "size": len(raw),
        }
    )


@router.post("/payments/{payment_id}/report-paid")
async def report_paid(
    payment_id: str,
    body: ReportPaidIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "customer")
    app, _order, index, stage = find_payment(payment_id)
    if app.customer_telegram_id != user.telegram_id:
        raise HTTPException(403, "Платёж недоступен")
    require_current_payment(app, index)
    if body.payment_stage is not None and int(body.payment_stage) != int(index):
        raise HTTPException(409, "Платёж изменился. Откройте актуальную карточку оплаты")
    uploads = payment_receipt_uploads(app)
    uploaded = uploads.get(body.receipt_file_id)
    if not uploaded:
        raise HTTPException(422, "Приложите чек: сначала загрузите файл через /receipts")
    if (
        uploaded.get("application_id") != app.id
        or int(uploaded.get("customer_id") or 0) != int(user.telegram_id)
        or int(uploaded.get("payment_index") or 0) != int(index)
    ):
        raise HTTPException(403, "Чек относится к другому платежу")
    receipt = dict(uploaded.get("receipt") or {})
    if not receipt.get("file_id"):
        raise HTTPException(422, "Чек не сохранён в хранилище")
    if body.comment.strip():
        receipt["comment"] = body.comment.strip()[:1000]
    updated = store.report_payment(app.id, receipt=receipt, payment_index=index)
    if not updated:
        raise HTTPException(409, "Платёж уже на проверке или изменился")
    uploads.pop(body.receipt_file_id, None)
    store.save()
    return envelope({"application_id": app.id, "payment_code": stage.get("payment_code"),
                     "status": "customer_reported_paid"})


@router.post("/payments/{payment_id}/confirm")
async def confirm_paid(
    payment_id: str,
    body: PaymentConfirmIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    app, _order, index, _stage = find_payment(payment_id)
    require_application_manager(app, user)
    require_current_payment(app, index)
    if app.status != "awaiting_payment":
        raise HTTPException(409, "Платёж не ожидает подтверждения")
    if not app.payment_receipt:
        raise HTTPException(409, "Заказчик не сообщил об оплате")
    updated, error = store.confirm_payment(
        app.id,
        actual_amount=int(round(body.confirmed_amount / 100)),
        manager_id=store.application_claimed_by(app.id),
        actor_id=user.telegram_id,
        manager_comment=body.manager_comment,
        payment_index=index,
        actor_role=role,
        source="api",
    )
    if not updated:
        if error == "PAYMENT_NOT_DUE":
            raise HTTPException(409, "Сначала подтвердите предыдущий этап оплаты")
        raise HTTPException(409, error or "Подтверждение недоступно")
    fresh = store.applications.get(app.id) or updated
    schedule = fresh.payment_schedule or fresh.payment_stages
    fresh_stage = schedule[index] if schedule and 0 <= index < len(schedule) else {}
    order = store.order_for_application(fresh.id)
    return envelope(
        {
            "application_id": fresh.id,
            "payment_code": fresh_stage.get("payment_code"),
            "payment_status": fresh_stage.get("payment_status"),
            "confirmed_amount": int(fresh_stage.get("confirmed_amount_rub") or 0) * 100,
            "remaining": (fresh.amount_due() or 0) * 100,
            "overpayment": int(fresh_stage.get("overpayment_rub") or 0) * 100,
            "application_status": fresh.status,
            "order_id": order.id if order else None,
        }
    )


@router.post("/payments/{payment_id}/reject")
async def reject_paid(
    payment_id: str,
    body: PaymentRejectIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    app, _order, index, stage = find_payment(payment_id)
    require_application_manager(app, user)
    require_current_payment(app, index)
    updated, error = store.reject_payment(
        app.id, manager_id=user.telegram_id,
        note=body.comment or body.reason_code,
        payment_index=index,
        actor_role=role,
        source="api",
    )
    if not updated:
        if error == "PAYMENT_NOT_DUE":
            raise HTTPException(409, "Сначала завершите предыдущий этап оплаты")
        raise HTTPException(409, error or "Отклонение недоступно")
    return envelope({"application_id": app.id, "payment_code": stage.get("payment_code"),
                     "status": "rejected"})



@router.post("/orders/from-application/{application_id}", status_code=201)
async def create_order_from_application(
    application_id: str,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "manager", "administrator", "superuser")
    app = find_app(application_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    existing = store.order_for_application(app.id)
    if existing:
        return envelope(order_payload(existing))
    if not app.first_paid_at:
        raise HTTPException(409, "Первый платёж ещё не подтверждён")
    role = _role(user)
    manager_id = store.application_claimed_by(app.id)
    if manager_id is None and role == "manager":
        manager_id = user.telegram_id
    order = store._create_order_from_application(
        app,
        manager_id=manager_id,
        actor_id=user.telegram_id,
        actor_role=role,
        source="api",
    )
    return envelope(order_payload(order))


@router.get("/orders/{order_id}")
async def get_order(order_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    role = _role(user)
    if role == "customer" and order.customer_telegram_id != user.telegram_id:
        raise HTTPException(403, "Заказ недоступен")
    if role == "executor" and order.executor_telegram_id != user.telegram_id:
        raise HTTPException(403, "Заказ недоступен")
    return envelope(order_payload(order))


@router.get("/orders/{order_id}/history")
async def get_order_history(order_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    rows = [
        row for row in getattr(store, "status_history", [])
        if str(row.get("entity_id")) in {order.id, order.application_id}
    ]
    return envelope({"order_id": order.id, "history": rows})


@router.post("/orders/{order_id}/transitions")
async def order_transition(
    order_id: str,
    body: TransitionIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "manager", "administrator", "superuser")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    updated, error = store.advance_order(order.id, action=body.action)
    if not updated:
        raise HTTPException(409, error or "Переход недоступен")
    return envelope(order_payload(updated))


@router.post("/orders/{order_id}/matching/start")
async def start_matching(order_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    require_role(user, "manager", "administrator", "superuser")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    from bot.executor_offers import create_offers_for_order

    store._start_order_matching(order.id)
    offers = create_offers_for_order(store, order.id)
    return envelope(
        {
            "order_id": order.id,
            "offers": [
                {
                    "executor_id": row.get("executor_telegram_id"),
                    "status": row.get("status"),
                    "score": row.get("score"),
                    "expires_at": row.get("expires_at"),
                }
                for row in offers
            ],
        }
    )


@router.post("/executor-offers/{offer_id}/accept")
async def accept_offer(offer_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    require_role(user, "executor")
    order, error = store.accept_executor_offer(offer_id, executor_id=user.telegram_id)
    if not order:
        raise HTTPException(409, error or "Предложение недоступно")
    return envelope(order_payload(order))


@router.post("/executor-offers/{offer_id}/reject")
async def reject_offer(
    offer_id: str,
    body: OfferRejectIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "executor")
    offer, error = store.reject_executor_offer(offer_id, executor_id=user.telegram_id)
    if not offer:
        raise HTTPException(409, error or "Предложение недоступно")
    offer["reject_reason"] = body.reason
    from bot.executor_offers import notify_pending_offers
    from bot.bot_client import with_bot as _with_bot

    pending = [
        row for row in store.executor_offers
        if row.get("order_id") == offer.get("order_id")
        and row.get("status") == "pending"
        and not row.get("notified_at")
    ]
    if pending:
        try:
            await _with_bot(lambda bot: notify_pending_offers(bot, pending))
        except Exception:
            pass
    return envelope({"ok": True, "next_offer_id": offer.get("next_offer_id")})



@router.post("/orders/{order_id}/deliverables")
async def upload_deliverables(
    order_id: str,
    body: DeliverablesIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "executor")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    files = [{"file_id": file_id, "name": file_id} for file_id in body.file_ids]
    row, error = store.submit_executor_work(order.id, user.telegram_id, files, body.executor_comment)
    if not row:
        raise HTTPException(409, error or "Сдача работы недоступна")
    return envelope({"order_id": order.id, "submission_id": row["id"], "status": order.status})


@router.post("/orders/{order_id}/quality-checks")
async def quality_check(
    order_id: str,
    body: QualityCheckIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "manager", "administrator", "superuser")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    row, error = store.review_executor_work(
        order.id,
        user.telegram_id,
        "accept" if body.decision == "accepted" else "revise",
        body.comment,
    )
    if not row:
        raise HTTPException(409, error or "Проверка недоступна")
    return envelope({"order_id": order.id, "status": order.status, "submission": row})


@router.post("/orders/{order_id}/revisions", status_code=201)
async def create_revision(
    order_id: str,
    body: RevisionIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    if order.status in {"closed", "cancelled", "refund_pending"}:
        raise HTTPException(409, "Заказ уже завершён")
    deadline = body.deadline.strip()
    if deadline:
        try:
            datetime.fromisoformat(deadline.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(422, "Некорректный срок доработки")
    event = {
        "id": uuid4().hex,
        "revision_type": body.revision_type,
        "description": body.description.strip()[:4000],
        "deadline": deadline or (order.deadline_at or ""),
        "actor_id": str(user.telegram_id),
        "actor_role": role,
        "at": utc_now_iso(),
        "status": "open",
    }
    order.revision_events.append(event)
    old_status = order.status
    if body.revision_type == "defect" and order.status in {"quality_review", "quality_accepted", "delivered"}:
        from bot.audit import record_status_change

        order.status = "revision"
        store.complete_tasks(order.id, task_types={"quality"}, save=False)
        record_status_change(
            store, entity_type="order", entity_id=order.id,
            old_status=old_status, new_status=order.status,
            actor_id=user.telegram_id, actor_role=role,
            reason="Менеджер оформил доработку по замечанию",
            source="api",
        )
    from bot.audit import record_audit

    record_audit(
        store, action="order.revision_created", entity_type="order", entity_id=order.id,
        actor_id=user.telegram_id, actor_role=role,
        new_value=event, reason=body.description[:2000], source="api",
    )
    store.save()
    return envelope({"order_id": order.id, "status": order.status, "revision": event})


@router.post("/orders/{order_id}/deliver")
async def deliver_order(order_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    require_role(user, "manager", "administrator", "superuser")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    if order.status == "quality_review":
        raise HTTPException(409, "Сначала примите работу через quality-checks")
    updated, error = store.advance_order(order.id, action="deliver_accepted")
    if not updated:
        raise HTTPException(409, error or "Выдача недоступна")
    return envelope(order_payload(updated))


@router.get("/orders/{order_id}/payout")
async def get_payout(order_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    role = _role(user)
    if role not in {"manager", "administrator", "superuser", "executor"}:
        raise HTTPException(403, "Недостаточно прав")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    if role == "executor" and order.executor_telegram_id != user.telegram_id:
        raise HTTPException(403, "Ведомость недоступна")
    if role != "executor":
        require_order_manager(order, user)
    statement = store.payout_statement(order.id)
    if not statement:
        raise HTTPException(404, "Ведомость не найдена")
    return envelope(statement)


@router.post("/payouts/{order_id}/adjustments")
async def payout_adjustment(
    order_id: str,
    body: PayoutAdjustmentApiIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    require_order_manager(order, user)
    statement, error = store.add_payout_adjustment(
        order_id,
        body.kind,
        int(round(body.amount_rub * 100)),
        body.reason,
        actor_id=user.telegram_id,
        actor_role=role,
    )
    if not statement:
        raise HTTPException(409, error or "Корректировка недоступна")
    return envelope(statement)



@router.get("/payouts")
async def list_payouts(
    executor_id: int | None = None,
    status: str = "",
    created_from: str = "",
    created_to: str = "",
    page: int = 1,
    page_size: int = 50,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = _role(user)
    if role == "executor":
        executor_id = user.telegram_id
    elif role not in {"manager", "administrator", "superuser"}:
        raise HTTPException(403, "Недостаточно прав")
    rows = list(store.executor_payouts)
    if executor_id is not None:
        rows = [row for row in rows if int(row.get("executor_id") or 0) == int(executor_id)]
    if status:
        rows = [row for row in rows if row.get("status") == status]
    if created_from:
        rows = [row for row in rows if str(row.get("created_at") or "") >= created_from]
    if created_to:
        rows = [row for row in rows if str(row.get("created_at") or "") <= created_to]
    rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    page = max(1, int(page))
    page_size = max(1, min(int(page_size), 200))
    start = (page - 1) * page_size
    return envelope(
        {
            "payouts": [
                {
                    "id": row.get("id"),
                    "order_id": row.get("order_id"),
                    "stage": row.get("stage"),
                    "executor_id": row.get("executor_id"),
                    "amount_kopecks": row.get("amount_kopecks"),
                    "currency": "RUB",
                    "status": row.get("status"),
                    "created_at": row.get("created_at"),
                    "paid_at": row.get("paid_at"),
                    "statement": row.get("statement_payload") or row.get("statement") or {},
                }
                for row in rows[start : start + page_size]
            ],
            "page": page,
            "page_size": page_size,
            "total": len(rows),
        }
    )


@router.post("/payouts", status_code=201)
async def create_payout(body: PayoutCreateIn, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    order = find_order(body.order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    require_order_manager(order, user)
    if int(order.executor_telegram_id or 0) != int(body.executor_id):
        raise HTTPException(422, "Исполнитель не назначен на заказ")
    if body.currency.upper() != "RUB":
        raise HTTPException(422, "Поддерживается только RUB")
    if order.status != "payout_pending":
        raise HTTPException(409, "Выплата доступна только после приёмки выполненной работы")
    existing = store.payout_for_order(order.id)
    if existing:
        if existing.get("status") == "paid":
            raise HTTPException(409, "Выплата уже проведена")
        return envelope(existing)
    server_amount = order.executor_payout_kopecks
    if server_amount is not None and int(server_amount) != int(body.amount):
        raise HTTPException(422, "Сумма не совпадает с рассчитанной выплатой")
    amount = int(server_amount if server_amount is not None else body.amount)
    if amount <= 0:
        raise HTTPException(422, "Сумма выплаты должна быть положительной")
    order.executor_payout_kopecks = amount
    from bot.payout_ledger import new_statement, to_payload

    statement = new_statement(amount)
    payout = {
        "id": uuid4().hex,
        "order_id": order.id,
        "executor_id": int(body.executor_id),
        "amount_kopecks": amount,
        "status": "pending",
        "statement": statement,
        "statement_payload": to_payload(statement),
        "created_at": utc_now_iso(),
        "created_by": str(user.telegram_id),
        "reason": body.reason.strip()[:1000],
    }
    store.executor_payouts.append(payout)
    from bot.audit import record_audit

    record_audit(
        store, action="payout.created", entity_type="payout", entity_id=payout["id"],
        actor_id=user.telegram_id, actor_role=role,
        new_value={"order_id": order.id, "executor_id": body.executor_id, "amount_kopecks": amount},
        reason=body.reason, source="api",
    )
    store.save()
    return envelope(payout)


@router.post("/payouts/{payout_id}/receipts", status_code=201)
async def upload_payout_receipt(
    payout_id: str,
    file: UploadFile = File(...),
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    payout = next((row for row in store.executor_payouts if str(row.get("id")) == payout_id), None)
    if not payout:
        raise HTTPException(404, "Выплата не найдена")
    order = find_order(str(payout.get("order_id") or ""))
    if not order:
        raise HTTPException(404, "Заказ не найден")
    require_order_manager(order, user)
    if order.status != "payout_pending" and "stage" not in payout:
        raise HTTPException(409, "Выплата доступна только после приёмки работы")
    if payout.get("status") != "requisites_confirmed" or not payout.get("requisites"):
        raise HTTPException(409, "Сначала исполнитель должен подтвердить реквизиты")
    if payout.get("receipt"):
        raise HTTPException(409, "Чек перевода уже приложен")
    raw = await file.read(_MAX_RECEIPT_BYTES + 1)
    if not raw:
        raise HTTPException(422, "Пустой файл чека")
    if len(raw) > _MAX_RECEIPT_BYTES:
        raise HTTPException(413, "Чек больше 20 МБ")
    filename = (file.filename or "payout-receipt").strip()[:200] or "payout-receipt"
    record = await store_uploaded_receipt(
        raw=raw,
        filename=filename,
        mime=file.content_type or "",
        scope_id=order.id,
        actor_id=user.telegram_id,
        idempotency_key=f"payout-receipt:{payout_id}:{uuid4().hex}",
        source="manager_payout_api",
    )
    payout["receipt"] = record
    from bot.audit import record_audit

    record_audit(
        store, action="payout.receipt_uploaded", entity_type="payout", entity_id=payout_id,
        actor_id=user.telegram_id, actor_role=role,
        new_value={"order_id": order.id, "name": filename, "size": len(raw)},
        reason="Чек перевода приложен через API", source="api",
    )
    store.save()
    return envelope({"id": payout_id, "order_id": order.id, "receipt": record})


@router.post("/payouts/{payout_id}/confirm")
async def confirm_payout(
    payout_id: str,
    body: PayoutConfirmIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    role = require_role(user, "manager", "administrator", "superuser")
    payout = next((row for row in store.executor_payouts if str(row.get("id")) == payout_id), None)
    if not payout:
        raise HTTPException(404, "Выплата не найдена")
    if payout.get("status") == "paid":
        raise HTTPException(409, "Выплата уже проведена")
    order_id = str(payout.get("order_id") or "")
    order = find_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    require_order_manager(order, user)
    if order.status != "payout_pending" and "stage" not in payout:
        raise HTTPException(409, "Выплата доступна только после приёмки выполненной работы")
    if any(item.get("status") == "open" for item in order.disputes):
        raise HTTPException(409, "По заказу открыт спор: выплата приостановлена")
    if payout.get("status") != "requisites_confirmed" or not payout.get("requisites"):
        raise HTTPException(409, "Нужны подтверждённые исполнителем реквизиты")
    if not payout.get("receipt") or not payout["receipt"].get("file_id"):
        raise HTTPException(409, "Приложите чек перевода перед подтверждением выплаты")
    if not body.payment_reference.strip():
        raise HTTPException(422, "Укажите номер или ссылку банковского перевода")
    updated, error = store.complete_executor_payout(
        order.id, user.telegram_id, payout_id=payout_id, actor_role=role
    )
    if not updated:
        raise HTTPException(409, error or "Подтверждение выплаты недоступно")
    payout.update(
        payment_reference=body.payment_reference.strip()[:200],
        payment_comment=body.comment.strip()[:2000],
    )
    statement = store.payout_statement(order.id, payout_id)
    if statement:
        payout["statement_payload"] = statement
    from bot.audit import record_audit

    record_audit(
        store, action="payout.confirmed", entity_type="payout", entity_id=payout_id,
        actor_id=user.telegram_id, actor_role=role,
        new_value={"payment_reference": payout["payment_reference"], "order_id": order.id},
        reason=body.comment, source="api",
    )
    store.save()
    return envelope(
        {
            "id": payout_id,
            "order_id": order.id,
            "status": payout.get("status"),
            "paid_at": payout.get("paid_at"),
            "payment_reference": payout["payment_reference"],
            "statement": payout.get("statement_payload") or {},
        }
    )


@router.get("/openapi.json")
async def openapi_contract(request: Request) -> dict[str, Any]:
    return request.app.openapi()


@router.get("/docs", include_in_schema=False)
async def contract_docs() -> Any:
    from fastapi.responses import HTMLResponse

    return HTMLResponse(
        '<!doctype html><meta charset="utf-8"><title>API v1</title>'
        '<h1>API v1</h1><p><a href="/api/v1/openapi.json">OpenAPI JSON</a></p>'
    )


@router.get("/sla/{entity_type}/{entity_id}")
async def get_sla(entity_type: str, entity_id: str, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    from bot.sla import sla_payload

    return envelope({"items": sla_payload(store, entity_type, entity_id)})



@router.get("/admin/users")
async def admin_users(user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    require_role(user, "administrator", "superuser")
    rows = [
        {"id": str(uid), "telegram_id": uid, "role": role}
        for uid, role in sorted(store.roles.items())
    ]
    return envelope({"users": rows})


@router.get("/admin/users/{user_id}")
async def admin_user_detail(user_id: int, user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    require_role(user, "administrator", "superuser")
    from bot.identifiers import customer_code, executor_code

    role = store.get_role(user_id)
    if role is None:
        raise HTTPException(404, "Пользователь не найден")
    data = {"id": str(user_id), "telegram_id": user_id, "role": role}
    if role == "customer":
        data["customer_number"] = customer_code(store, user_id)
    if role == "executor":
        data["executor_number"] = executor_code(store, user_id)
        data["meta"] = store.admin_executor_meta.get(str(user_id), {})
    return envelope(data)


@router.post("/admin/users/{user_id}/roles")
async def admin_set_role(
    user_id: int,
    body: RoleIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "administrator", "superuser")
    from bot.audit import record_audit

    old = store.get_role(user_id)
    store.set_role(user_id, body.role)
    record_audit(
        store, action="user.role_changed", entity_type="user", entity_id=str(user_id),
        actor_id=user.telegram_id, actor_role=_role(user),
        old_value={"role": old}, new_value={"role": body.role}, source="api",
    )
    store.save()
    return envelope({"id": str(user_id), "role": body.role})


@router.post("/admin/users/{user_id}/status")
async def admin_set_user_status(
    user_id: int,
    body: UserStatusIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "administrator", "superuser")
    from bot.audit import record_audit

    paused = set(store.executor_paused)
    if body.status == "paused":
        paused.add(user_id)
    else:
        paused.discard(user_id)
    store.executor_paused = sorted(paused)
    record_audit(
        store, action="user.status_changed", entity_type="user", entity_id=str(user_id),
        actor_id=user.telegram_id, actor_role=_role(user),
        new_value={"status": body.status}, reason=body.reason, source="api",
    )
    store.save()
    return envelope({"id": str(user_id), "status": body.status})


@router.get("/admin/settings")
async def admin_get_settings(user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    require_role(user, "administrator", "superuser")
    from bot.pricing import registry

    return envelope(registry(store))


@router.patch("/admin/settings/{key}")
async def admin_patch_setting(
    key: str,
    body: SettingIn,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "administrator", "superuser")
    from bot.pricing import update_parameters

    try:
        snapshot = update_parameters(store, {key: body.value}, actor_id=user.telegram_id, reason="API")
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    store.save()
    return envelope(snapshot)


@router.get("/admin/audit")
async def admin_audit(
    entity_type: str = "",
    entity_id: str = "",
    limit: int = 200,
    user: WebAppUser = Depends(api_actor),
) -> dict[str, Any]:
    require_role(user, "administrator", "superuser")
    from bot.audit import audit_rows, verify_audit_chain

    ok, message = verify_audit_chain(store)
    return envelope(
        {
            "rows": audit_rows(store, entity_type=entity_type, entity_id=entity_id, limit=limit),
            "integrity": {"ok": ok, "message": message},
        }
    )


@router.get("/admin/reports")
async def admin_reports(user: WebAppUser = Depends(api_actor)) -> dict[str, Any]:
    require_role(user, "administrator", "superuser")
    from bot.payment_schedule import due_remaining

    paid = sum(
        int(stage.get("confirmed_amount_rub") or 0)
        for app in store.applications.values()
        for stage in (app.payment_schedule or [])
    )
    due = sum(
        due_remaining(stage)
        for app in store.applications.values()
        for stage in (app.payment_schedule or [])
    )
    return envelope(
        {
            "applications": len(store.applications),
            "orders": len(store.orders),
            "paid_rub": paid,
            "outstanding_rub": due,
            "executor_payouts": len(store.executor_payouts),
        }
    )

