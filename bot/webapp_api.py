"""HTTP API для Telegram Mini App менеджера."""

from __future__ import annotations

from bot.manager_api_schemas import (
    ConfirmPaymentIn as ConfirmPaymentIn,
    DisputeResolveIn as DisputeResolveIn,
    OrderAdvanceIn as OrderAdvanceIn,
    OrderDeadlineIn as OrderDeadlineIn,
    PaymentStageIn as PaymentStageIn,
    PayoutConfirmIn as PayoutConfirmIn,
    QuoteIn as QuoteIn,
    RejectPaymentIn as RejectPaymentIn,
    SendMessageIn as SendMessageIn,
    WorkDeliveryIn as WorkDeliveryIn,
    WorkReviewIn as WorkReviewIn,
)

from bot.api_errors import call_domain, call_domain_async
from bot import manager_payout_actions_service
from bot import manager_order_actions_service

import hashlib
import asyncio
import time
import re
from pathlib import Path
from urllib.parse import quote

from aiogram import Bot
from aiogram.types import BufferedInputFile, InputMediaDocument, InputMediaPhoto

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from bot import manager_order_service as order_service
from bot.template_api import router as template_router
from bot.config import settings
from bot.webapp_auth import init_data_from_request as _init_data_from_request
from bot.webapp_dependencies import get_webapp_user
from bot.webapp_files import content_disposition_filename as _content_disposition_filename
from bot.file_http import browser_download_page as _browser_download_html
from bot.manager_chat import (
    deliver_attachment_to_customer,
    deliver_attachments_batch,
    deliver_to_customer,
    resolve_content_mime,
)
from bot.storage import store
from bot.file_download_token import make_file_download_token, verify_file_download_token
from bot.webapp_auth import (
    WebAppUser,
    dev_user_from_headers,
    is_manager,
    parse_init_data,
)
from bot.webapp_inbox import manager_attention_applications
from bot.webapp_files import (
    application_files,
    attachment_display_filename,
    download_telegram_file,
    file_belongs_to_application,
)
from bot.xlsx_preview import xlsx_preview_html
from bot.manager_presenters import (
    application_item,
    application_item_from_queue,
    message_item,
    order_item,
)
from services.crm.modules.applications import lifecycle as application_lifecycle

from bot.webapp_order_inbox import manager_attention_orders

WEBAPP_DIR = Path(__file__).resolve().parent.parent / "webapp" / "manager_chat"
CUSTOMER_PAYMENT_DIR = (
    Path(__file__).resolve().parent.parent / "webapp" / "customer" / "payment"
)

from bot.webapp_production import cors_allow_origins, validate_production_settings

validate_production_settings()

app = FastAPI(title="Manager WebApp API", docs_url=None, redoc_url=None)

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allow_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_API_IDEMPOTENCY: dict[str, tuple[int, bytes, str, dict[str, object]]] = {}


def _idempotency_identity(request: Request) -> str:
    """Partition idempotency cache by the credentials actually sent.

    A response produced for an authenticated principal must never be replayed to
    an anonymous request (or to a different account) that guesses the same
    ``Idempotency-Key``.  We therefore hash every accepted auth source instead
    of using only one preferred header.
    """
    parts: list[str] = []
    authorization = (request.headers.get("Authorization") or "").strip()
    if authorization:
        parts.append(f"authorization={authorization}")
    init_data = (request.headers.get("X-Telegram-Init-Data") or "").strip()
    if init_data:
        parts.append(f"init-data={init_data}")
    query_init_data = (request.query_params.get("tgWebAppData") or "").strip()
    if query_init_data:
        parts.append(f"query-init-data={query_init_data}")
    if settings.dev_bypass_enabled:
        for header in (
            "X-Dev-Customer-Id",
            "X-Dev-Manager-Id",
            "X-Dev-Admin-Id",
            "X-Dev-User-Id",
        ):
            value = (request.headers.get(header) or "").strip()
            if value:
                parts.append(f"{header.lower()}={value}")
    if not parts:
        return "anonymous"
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


@app.middleware("http")
async def api_contract_idempotency(request: Request, call_next):
    """Repeat safe POST/PATCH/PUT/DELETE for /api/v1 by Idempotency-Key."""
    key = (request.headers.get("Idempotency-Key") or "").strip()
    if (
        not key
        or not request.url.path.startswith("/api/v1/")
        or request.method not in {"POST", "PUT", "PATCH", "DELETE"}
    ):
        return await call_next(request)
    identity = _idempotency_identity(request)
    cache_key = f"{identity}:{request.method}:{request.url.path}:{key}"
    from bot.crm_idempotency import load_response, save_response

    fingerprint = hashlib.sha256(request.url.query.encode() + b"\0" + await request.body()).hexdigest()
    try:
        cached = load_response(cache_key, fingerprint, _API_IDEMPOTENCY)
    except DomainError as exc:
        return await domain_error_response(request, exc)
    if cached:
        status, body, media_type, actor_meta = cached
        from bot.contract_api import _role, api_actor, revalidate_idempotency_guards

        try:
            actor = await api_actor(request)
        except HTTPException as exc:
            return await api_contract_http_error(request, exc)
        role = _role(actor)
        if (
            int(actor_meta.get("actor_id") or 0) != int(actor.telegram_id)
            or str(actor_meta.get("actor_role") or "") != role
        ):
            return await api_contract_http_error(
                request,
                HTTPException(
                    403,
                    "Полномочия изменились. Повторите операцию после обновления доступа.",
                ),
            )
        guard_error = revalidate_idempotency_guards(
            actor, role, actor_meta.get("guards") or ()
        )
        if guard_error:
            return await api_contract_http_error(request, HTTPException(403, guard_error))
        return Response(
            content=body,
            status_code=status,
            media_type=media_type,
            headers={"X-Idempotent-Replay": "1"},
        )
    response = await call_next(request)
    media_type = response.headers.get("content-type", "")
    if response.status_code >= 400 or not media_type.startswith("application/json"):
        return response
    from bot.contract_api import _role, api_actor

    try:
        actor = await api_actor(request)
    except HTTPException:
        return response
    role = _role(actor)
    if not role:
        return response
    actor_meta = {
        "actor_id": int(actor.telegram_id),
        "actor_role": role,
        "guards": list(getattr(request.state, "idempotency_guards", None) or ()),
    }
    body = b""
    async for chunk in response.body_iterator:
        body += chunk if isinstance(chunk, bytes) else str(chunk).encode()
    save_response(cache_key, fingerprint,
                  (response.status_code, body, media_type, actor_meta), _API_IDEMPOTENCY)
    headers = {
        name: value
        for name, value in response.headers.items()
        if name.lower() not in {"content-length", "content-type"}
    }
    return Response(
        content=body,
        status_code=response.status_code,
        media_type=media_type,
        headers=headers,
    )


from bot.api_errors import api_contract_http_error, api_contract_validation_error, domain_error_response
from bot.domain_errors import DomainError

app.add_exception_handler(StarletteHTTPException, api_contract_http_error)
app.add_exception_handler(RequestValidationError, api_contract_validation_error)
app.add_exception_handler(DomainError, domain_error_response)


_INTERNAL_IDEMPOTENCY: dict[str, tuple[int, bytes, str, dict[str, object]]] = {}


@app.middleware("http")
async def internal_idempotency(request: Request, call_next):
    """Repeat safe POST/PATCH/DELETE for /internal/v1 by Idempotency-Key.

    Unlike the /api/v1 handler, the actor is authenticated from the signed headers,
    so a replay is served only after the signature is re-verified.
    """
    key = (request.headers.get("Idempotency-Key") or "").strip()
    if (
        not key
        or not request.url.path.startswith("/internal/v1/")
        or request.method not in {"POST", "PUT", "PATCH", "DELETE"}
    ):
        return await call_next(request)
    body = await request.body()
    from services.telegram_service.signing import HEADER_ACTOR, HEADER_KEY_ID

    acting_raw = (request.headers.get(HEADER_ACTOR) or "").strip()
    kid = (request.headers.get(HEADER_KEY_ID) or "").strip()
    identity = hashlib.sha256(f"{acting_raw}\n{kid}".encode()).hexdigest()
    cache_key = f"{identity}:{request.method}:{request.url.path}:{key}"
    fingerprint = hashlib.sha256(request.url.query.encode() + b"\0" + body).hexdigest()
    from bot.crm_idempotency import load_response, save_response

    try:
        cached = load_response(cache_key, fingerprint, _INTERNAL_IDEMPOTENCY)
    except DomainError as exc:
        return await domain_error_response(request, exc)
    if cached is not None:
        from bot.service_auth import verify_replay_signature

        acting = verify_replay_signature(request, body)
        if acting is None:
            return await api_contract_http_error(
                request, HTTPException(401, detail={"code": "bad_signature", "message": "Подпись запроса не совпадает"}),
            )
        status, cached_body, media_type, actor_meta = cached
        if int(actor_meta.get("actor_id") or 0) != int(acting):
            return await api_contract_http_error(
                request, HTTPException(403, detail={"code": "object_access_denied", "message": "Полномочия изменились"}),
            )
        return Response(
            content=cached_body, status_code=status, media_type=media_type,
            headers={"X-Idempotent-Replay": "1"},
        )
    response = await call_next(request)
    media_type = response.headers.get("content-type", "")
    if response.status_code >= 400 or not media_type.startswith("application/json"):
        return response
    response_body = b""
    async for chunk in response.body_iterator:
        response_body += chunk if isinstance(chunk, bytes) else str(chunk).encode()
    save_response(
        cache_key, fingerprint,
        (response.status_code, response_body, media_type, {"actor_id": int(acting_raw or 0)}),
        _INTERNAL_IDEMPOTENCY,
    )
    headers = {
        name: value
        for name, value in response.headers.items()
        if name.lower() not in {"content-length", "content-type"}
    }
    return Response(
        content=response_body, status_code=response.status_code,
        media_type=media_type, headers=headers,
    )


_APPLICATION_PAYMENT_PATHS = re.compile(
    r"^/api/manager/applications/(?P<app_id>[^/]+)/payment/(?:confirm|reject)$"
)


def _request_scope(request: Request) -> set[str] | None:
    """Derive a single-application scope for payment decision endpoints.

    Confirming or rejecting a payment mutates exactly one application (and,
    through it, its order, work tasks and financial sources).  Entering the
    CRM transaction with that scope avoids loading every other application and
    avoids touching the financial sources of unrelated applications.
    """
    if request.method != "POST":
        return None
    match = _APPLICATION_PAYMENT_PATHS.match(request.url.path)
    if match is None:
        return None
    return {match.group("app_id")}


@app.middleware("http")
async def crm_request_transaction(request: Request, call_next):
    from bot.crm_unit_of_work import transaction

    from services.telegram_service.protocol import INGRESS_PATH

    if request.url.path in {INGRESS_PATH, "/api/superuser/system/backups/upload"}:
        return await call_next(request)
    if not request.url.path.startswith(("/api/", "/internal/", "/materials/", "/r/")):
        return await call_next(request)
    async with transaction(scope=_request_scope(request)) as work:
        response = await call_next(request)
        if work is not None and response.status_code >= 400:
            work.rollback_only = True
        return response


@app.middleware("http")
async def webapp_http_middleware(request: Request, call_next):

    t0 = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - t0
    p = request.url.path
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if p.startswith(("/manager-v2", "/manager", "/admin", "/owner", "/superuser", "/customer", "/executor", "/materials", "/api")):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://telegram.org; "
            "connect-src 'self' https:; "
            "img-src 'self' data: blob: https:; "
            "style-src 'self' 'unsafe-inline'; "
            "frame-src 'self' blob:; "
            "object-src 'none'; "
            "base-uri 'none'"
        )
    # Mini App entry pages must work inside client and tunnel wrapper frames.
    if p not in {"/", "/manager-v2", "/manager/chat", "/manager/staff-inbox", "/admin", "/owner", "/superuser", "/customer/payment", "/executor/payments"}:
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
    if p.startswith(("/manager-static/__bundle.css", "/manager-static/__bundle.js")):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif p == "/" or p.startswith(("/static", "/manager-static", "/executor", "/api", "/materials")):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    log_path = WEBAPP_DIR.parent.parent / "data" / "webapp_access.log"
    try:
        if log_path.exists() and log_path.stat().st_size > 5_000_000:
            backup = log_path.with_suffix(".log.1")
            if backup.exists():
                backup.unlink()
            log_path.replace(backup)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(
                f"{response.status_code} {request.method} {'/materials/[token]' if '/materials/' in p else p} {elapsed:.3f}s\n"
            )
    except OSError:
        pass
    return response


def _user_for_file_download(request: Request, app_id: str, file_id: str, app=None) -> WebAppUser:
    """Авторизация файла: initData (заголовки/параметр) или краткоживущий ?dl=.

    Подписанная ссылка выдаётся на конкретного пользователя и файл. Заказчику её выдают
    только для файлов его заявки (чеки возврата и т.п.), поэтому он допускается при совпадении.
    """
    dev = dev_user_from_headers(dict(request.headers))
    if dev:
        return dev
    init_data = _init_data_from_request(request)
    if init_data:
        user = parse_init_data(init_data)
        if user and is_manager(user.telegram_id):
            return user
    dl = (request.query_params.get("dl") or "").strip()
    if dl:
        uid = verify_file_download_token(dl, app_id, file_id)
        customer_link = (
            app is not None
            and uid is not None
            and store.get_role(uid) == "customer"
            and uid == getattr(app, "customer_telegram_id", None)
        )
        if uid is not None and (is_manager(uid) or customer_link):
            return WebAppUser(telegram_id=uid, username=None)
        raise HTTPException(
            status_code=401,
            detail="Ссылка для скачивания устарела — закройте панель и нажмите «Скачать» снова.",
        )
    raise HTTPException(
        status_code=401,
        detail="Нет initData — закройте панель и откройте снова кнопкой «📱 Панель» в боте (не по ссылке ngrok в браузере).",
    )


def _resolve_app(app_id: str):
    if app_id in store.applications:
        return store.applications[app_id]
    return store.find_by_id_prefix(app_id[:8])


def _resolve_order(order_id: str):
    if order_id in store.orders:
        return store.orders[order_id]
    return store.find_order_by_id_prefix(order_id[:8])


def _manager_counts(manager_telegram_id: int) -> dict[str, int]:
    return {
        "new": len(store.manager_new_pool_applications()),
        "mine": len(store.manager_in_progress_items(manager_telegram_id)),
        "attention": len(manager_attention_applications(manager_telegram_id)),
    }


def _order_counts(manager_telegram_id: int) -> dict[str, int]:
    arch = store.manager_orders_archive()
    return {
        "new": len(store.manager_new_pool_orders()),
        "mine": len(store.manager_in_progress_orders(manager_telegram_id)),
        "payout": sum(1 for o in store.manager_in_progress_orders(manager_telegram_id) if o.status == "payout_pending"),
        "attention": len(manager_attention_orders(manager_telegram_id)),
        "archive": len(arch),
        "archive_closed": sum(1 for o in arch if o.status == "closed"),
        "archive_cancelled": sum(1 for o in arch if o.status == "cancelled"),
    }


_PAYMENT_ERR = {
    "NOT_FOUND": "Заявка не найдена",
    "BAD_STATUS": "Сейчас нельзя выполнить операцию с оплатой",
    "NO_TASK": "Нет ожидающей проверки оплаты",
    "NO_RECEIPT": "Клиент не приложил чек",
}

_CLAIM_ERR = {
    "TASK_ALREADY_CLAIMED": "Заявку уже взял другой менеджер",
    "NOT_FOUND": "Нет задач в очереди по заявке",
}


def _app_item(a, **kwargs) -> dict:
    return application_item(store, a, **kwargs)


def _order_item(o, **kwargs) -> dict:
    return order_item(store, o, **kwargs)


def _app_item_from_queue(it: dict, **kwargs) -> dict:
    return application_item_from_queue(store, it, **kwargs)


def _message_item(m: dict, *, application_id: str) -> dict:
    return message_item(store, m, application_id=application_id)


def _queue_by_application() -> dict[str, dict]:
    """Один проход queue_items() на весь HTTP-запрос списка."""
    return {
        it["application_id"]: it
        for it in store.queue_items()
        if it.get("kind") == "application" and it.get("application_id")
    }


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"ok": "1"}


@app.get("/api/webapp-config")
async def webapp_config() -> dict:
    mids = sorted(settings.manager_ids())
    return {
        "dev_bypass": settings.dev_bypass_enabled,
        "dev_manager_id": mids[0] if settings.dev_bypass_enabled and mids else None,
        "payment_requisites_template": (settings.payment_requisites_template or "").strip(),
    }


@app.get("/api/manager/me")
async def manager_me(user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return {
        "telegram_id": user.telegram_id,
        "username": user.username,
        "panel_url": (settings.webapp_public_url or "").strip() or None,
    }


@app.get("/api/manager/applications")
async def list_applications(
    scope: str = "new",
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    scope = (scope or "new").strip().lower()
    if scope not in ("new", "mine", "attention"):
        raise HTTPException(400, "scope: new | mine | attention")
    mid = user.telegram_id
    queue_by_app = _queue_by_application()
    if scope == "new":
        items = [
            _app_item(a, manager_telegram_id=mid, queue_by_app=queue_by_app)
            for a in store.manager_new_pool_applications()
        ]
        for item in items:
            item.update(description="", discipline="", work_details={}, client_message_count=0,
                        last_preview="—", customer_telegram_id=None, last_client_at="")
    elif scope == "attention":
        items = [
            _app_item(
                a,
                manager_telegram_id=mid,
                attention_kind=kind,
                queue_by_app=queue_by_app,
            )
            for a, kind in manager_attention_applications(mid)
        ]
    else:
        items = [
            _app_item_from_queue(
                it, manager_telegram_id=mid, queue_by_app=queue_by_app
            )
            for it in store.manager_in_progress_items(mid)
        ]
    return {
        "manager_telegram_id": mid,
        "scope": scope,
        "entity": "application",
        "counts": _manager_counts(mid),
        "applications": items,
    }


@app.get("/api/manager/orders")
async def list_orders(
    scope: str = "new",
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    scope = (scope or "new").strip().lower()
    if scope not in ("new", "mine", "attention", "archive"):
        raise HTTPException(400, "scope: new | mine | attention | archive")
    mid = user.telegram_id
    if scope == "archive":
        items = [
            _order_item(o, manager_telegram_id=mid)
            for o in store.manager_orders_archive()
            if o.manager_telegram_id == mid
        ]
    elif scope == "new":
        items = [
            _order_item(o, manager_telegram_id=mid)
            for o in store.manager_new_pool_orders()
        ]
    elif scope == "attention":
        items = [
            _order_item(o, manager_telegram_id=mid, attention_kind=kind)
            for o, kind in manager_attention_orders(mid)
        ]
    else:
        items = [
            _order_item(o, manager_telegram_id=mid)
            for o in store.manager_in_progress_orders(mid)
        ]
        items.sort(key=lambda item: bool(item.get("executor_unread")), reverse=True)
    return {
        "manager_telegram_id": mid,
        "scope": scope,
        "entity": "order",
        "counts": _order_counts(mid),
        "applications": items,
    }


@app.get("/api/manager/orders/{order_id}")
async def get_order(
    order_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    application = store.applications.get(order.application_id)
    if not application:
        raise HTTPException(404, "Заявка не найдена")
    from bot.manager_panel import accessible
    accessible(store, application, user.telegram_id)
    return _order_item(order, manager_telegram_id=user.telegram_id)


@app.post("/api/manager/orders/{order_id}/reassign")
async def reassign_order(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await call_domain_async(manager_order_actions_service.reassign_order, store, order_id, user)


@app.post("/api/manager/orders/{order_id}/resume-executor")
async def resume_order_executor(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await order_service.resume_order_executor(store, order_id, user.telegram_id)


@app.post("/api/manager/orders/{order_id}/disputes/{dispute_id}/resolve")
async def resolve_customer_dispute(order_id: str, dispute_id: str, body: DisputeResolveIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await call_domain_async(manager_order_actions_service.resolve_customer_dispute, store, order_id, dispute_id, body, user)


@app.post("/api/manager/orders/{order_id}/executor-acceptance/seen")
async def acknowledge_executor_acceptance(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await order_service.acknowledge_executor_acceptance(store, order_id, user.telegram_id)


@app.post("/api/manager/orders/{order_id}/claim")
async def post_order_claim(
    order_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    return await call_domain_async(manager_order_actions_service.post_order_claim, store, order_id, user)


@app.post("/api/manager/orders/{order_id}/advance")
async def post_order_advance(
    order_id: str,
    body: OrderAdvanceIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    return await call_domain_async(manager_order_actions_service.post_order_advance, store, order_id, body, user)


@app.post("/api/manager/orders/{order_id}/complete")
async def post_order_complete(
    order_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    return await call_domain_async(manager_order_actions_service.post_order_complete, store, order_id, user)


@app.post("/api/manager/orders/{order_id}/refuse")
async def post_order_refuse(
    order_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    return await call_domain_async(manager_order_actions_service.post_order_refuse, store, order_id, user)


@app.get("/api/manager/orders/{order_id}/messages")
async def get_order_messages(
    order_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    app = store.applications.get(order.application_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    from bot.manager_panel import accessible
    accessible(store, app, user.telegram_id)
    rows = store.conversation_for_application(app.id, limit=150)
    return {
        "application_id": app.id,
        "order_id": order.id,
        "id_short": order.id[:8],
        "messages": [_message_item(r, application_id=app.id) for r in rows],
    }


def _executor_chat_order(order_id: str, user: WebAppUser, *, sending: bool = False):
    from services.crm.modules.orders.service import executor_chat_order
    return call_domain(executor_chat_order, store, order_id, user.telegram_id, sending=sending)


@app.put("/api/manager/orders/{order_id}/deadline")
async def set_order_deadline(order_id: str, body: OrderDeadlineIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await order_service.set_order_deadline(store, order_id, user.telegram_id, body.deadline_at)


@app.get("/api/manager/orders/{order_id}/work-submissions")
async def list_work_submissions(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _executor_chat_order(order_id, user)
    return {"submissions": store.submissions_for_order(order.id), "status": order.status}


@app.post("/api/manager/orders/{order_id}/work-submissions/review")
async def review_work_submission(order_id: str, body: WorkReviewIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await call_domain_async(manager_order_actions_service.review_work_submission, store, order_id, body, user)


from bot.app_locks import application_lock as _application_lock


@app.post("/api/manager/orders/{order_id}/work-submissions/deliver")
async def deliver_work_files(order_id: str, body: WorkDeliveryIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _executor_chat_order(order_id, user, sending=True)
    from bot.manager_delivery_service import validate_legacy_delivery_indices
    from bot.manager_finance_service import LegacyActor, catalog_ids_for_submission_indices, dispatch_delivery_manifest

    async with _application_lock(order.application_id):
        row = next((r for r in store.submissions_for_order(order.id) if r.get("id") == body.submission_id), None)
        app = store.applications.get(order.application_id)
        if any(d.get("status") == "open" for d in order.disputes):
            raise HTTPException(409, "По заказу открыт спор: выдача приостановлена")
        all_submissions = store.submissions_for_order(order.id)
        if not row or not all_submissions or row.get("id") != all_submissions[-1].get("id") or row.get("status") != "accepted" or order.status != "quality_accepted" or not app or app.status != "in_progress":
            raise HTTPException(409, "Передача доступна для принятой работы после подтверждения оплаты заказчика")
        indices = list(dict.fromkeys(body.indices))
        already = set(row.get("customer_delivered_indices") or [])
        pending = [i for i in indices if i not in already]
        call_domain(validate_legacy_delivery_indices, row, pending or indices)
        if not pending:
            return {"sent": [], "failed": [], "already_sent": indices}
        ids = call_domain(catalog_ids_for_submission_indices, store, app, row, pending)
        await call_domain_async(dispatch_delivery_manifest,
            store,
            app,
            LegacyActor(user.telegram_id),
            order,
            row,
            ids,
            require_executor_indices=True,
            advance_on_complete=False,
        )
        after = set(row.get("customer_delivered_indices") or [])
        sent = sorted(after - already)
        return {"sent": sent, "failed": [], "already_sent": [i for i in indices if i in already]}


@app.get("/api/manager/orders/{order_id}/work-submissions/{submission_id}/files/{index}")
async def download_work_file(order_id: str, submission_id: str, index: int, user: WebAppUser = Depends(get_webapp_user)) -> Response:
    order = _executor_chat_order(order_id, user)
    row = next((r for r in store.submissions_for_order(order.id) if r.get("id") == submission_id), None)
    files = (row or {}).get("files") or []
    if index < 0 or index >= len(files):
        raise HTTPException(404, "Файл не найден")
    item = files[index]
    async def load(bot: Bot):
        return await download_telegram_file(bot, item["file_id"])
    try:
        data, mime, filename = await _with_bot(load)
    except Exception:
        raise HTTPException(502, "Не удалось скачать файл")
    return Response(content=data, media_type=mime, headers={"Content-Disposition": _content_disposition_filename(item.get("name") or filename, inline=False), "Cache-Control": "no-store"})


def _payout_for_manager(order_id: str, user: WebAppUser):
    order = _executor_chat_order(order_id, user)
    payout = next((p for p in store.executor_payouts if p.get("order_id") == order.id), None)
    if not payout:
        raise HTTPException(404, "Выплата не найдена")
    return order, payout


@app.post("/api/manager/orders/{order_id}/payout/receipt")
async def upload_payout_receipt(order_id: str, file: UploadFile = File(...), user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await call_domain_async(manager_payout_actions_service.upload_payout_receipt, store, _with_bot, order_id, file, user)


@app.post("/api/manager/orders/{order_id}/payout/confirm")
async def confirm_executor_payout(order_id: str, body: PayoutConfirmIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await call_domain_async(manager_payout_actions_service.confirm_executor_payout, store, _with_bot, order_id, body, user)


@app.post("/api/manager/orders/{order_id}/payout/discard")
async def discard_payout_receipt(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await call_domain_async(manager_payout_actions_service.discard_payout_receipt, store, order_id, user)


@app.get("/api/manager/orders/{order_id}/payout/receipt/{kind}")
async def download_payout_receipt(order_id: str, kind: str, user: WebAppUser = Depends(get_webapp_user)) -> Response:
    order, payout = _payout_for_manager(order_id, user)
    receipt = (payout.get("receipt_draft") or {}).get("receipt") if kind == "draft" else payout.get("receipt") if kind == "paid" else None
    if not receipt or not receipt.get("file_id"):
        raise HTTPException(404, "Чек не найден")
    try:
        async def load(bot: Bot):
            return await download_telegram_file(bot, receipt["file_id"])
        data, mime, filename = await _with_bot(load)
    except Exception:
        raise HTTPException(502, "Не удалось скачать чек")
    return Response(content=data, media_type=mime, headers={"Content-Disposition": _content_disposition_filename(receipt.get("name") or filename, inline=False), "Cache-Control": "no-store"})


@app.get("/api/manager/orders/{order_id}/executor-chat")
async def executor_chat_history(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await call_domain_async(manager_payout_actions_service.executor_chat_history, store, order_id, user)


@app.post("/api/manager/orders/{order_id}/executor-chat")
async def executor_chat_send(order_id: str, body: SendMessageIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return await call_domain_async(manager_payout_actions_service.executor_chat_send, store, _with_bot, order_id, body, user)


@app.post("/api/manager/orders/{order_id}/executor-chat/file")
async def executor_chat_upload(order_id: str, file: UploadFile = File(...), caption: str = Form(""), reply_to_msg_id: str = Form(""), user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _executor_chat_order(order_id, user, sending=True)
    raw = await file.read(20 * 1024 * 1024 + 1)
    if not raw or len(raw) > 20 * 1024 * 1024:
        raise HTTPException(400, "Файл пуст или больше 20 МБ")
    name = (file.filename or "file.bin")[:200]
    caption = caption.strip()
    if len(caption) > 900:
        raise HTTPException(400, "Подпись к файлу должна быть не длиннее 900 символов")
    reply_id = reply_to_msg_id if any(r.get("id") == reply_to_msg_id for r in store.executor_conversation(order.id)) else None
    replied = next((r for r in store.executor_conversation(order.id) if r.get("id") == reply_id), None)
    async def send(bot: Bot):
        from html import escape
        quote = ("\n↪ " + escape((replied.get("text") or "📎 Вложение")[:80])) if replied else ""
        return await bot.send_document(order.executor_telegram_id, BufferedInputFile(raw, filename=name), caption=f"Файл от менеджера по заказу {order.id[:8]}" + quote + ("\n" + escape(caption) if caption else ""))
    try:
        sent = await _with_bot(send)
    except Exception:
        raise HTTPException(502, "Не удалось доставить файл исполнителю")
    row = store.add_executor_message(order.id, "manager", user.telegram_id, text=caption, attachment={"file_id": sent.document.file_id, "name": name, "kind": "document"}, reply_to_msg_id=reply_id)
    if getattr(sent, "message_id", None):
        row["telegram_message_id"] = sent.message_id
        store.save()
    from bot.executor_notify import notify_executor_messages
    try:
        async def notify(bot: Bot):
            await notify_executor_messages(bot, order.executor_telegram_id)
        await _with_bot(notify)
    except Exception:
        pass
    return {"delivered": True}


@app.post("/api/manager/orders/{order_id}/executor-chat/files")
async def executor_chat_upload_group(order_id: str, files: list[UploadFile] = File(...), caption: str = Form(""), reply_to_msg_id: str = Form(""), idempotency_key: str = Form(""), user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _executor_chat_order(order_id, user, sending=True)
    key = idempotency_key.strip()
    if not key or len(key) > 80:
        raise HTTPException(400, "Не указан идентификатор отправки")
    previous = [r for r in store.executor_conversation(order.id) if r.get("batch_key") == key and r.get("sender_id") == user.telegram_id]
    if previous:
        return {"delivered": True, "count": len(previous)}
    if len(files) < 2 or len(files) > 10 or len(caption.strip()) > 900:
        raise HTTPException(400, "Нужно от 2 до 10 файлов и подпись до 900 символов")
    items = []
    for file in files:
        raw = await file.read(20 * 1024 * 1024 + 1)
        if not raw or len(raw) > 20 * 1024 * 1024:
            raise HTTPException(400, "Файл пуст или больше 20 МБ")
        name = (file.filename or "file.bin")[:200]
        mime = resolve_content_mime(raw, (file.content_type or "").split(";", 1)[0], name)
        items.append((raw, name, mime))
    reply_id = reply_to_msg_id if any(r.get("id") == reply_to_msg_id for r in store.executor_conversation(order.id)) else None
    all_photos = all(mime.startswith("image/") for _, _, mime in items)
    from html import escape
    cap = f"Файлы от менеджера по заказу {order.id[:8]}" + ("\n" + escape(caption.strip()) if caption.strip() else "")
    media = [(InputMediaPhoto if all_photos else InputMediaDocument)(media=BufferedInputFile(raw, filename=name), caption=cap if i == 0 else None) for i, (raw, name, _) in enumerate(items)]
    async def send(bot: Bot):
        return await bot.send_media_group(order.executor_telegram_id, media=media)
    try:
        sent = await _with_bot(send)
    except Exception:
        raise HTTPException(502, "Не удалось подтвердить отправку группы. Проверьте переписку перед повтором.")
    for i, (message, (_, name, _)) in enumerate(zip(sent, items)):
        file_id = message.photo[-1].file_id if all_photos and message.photo else message.document.file_id
        row = store.add_executor_message(order.id, "manager", user.telegram_id, text=caption.strip() if i == 0 else "", attachment={"file_id": file_id, "name": name, "kind": "photo" if all_photos else "document"}, reply_to_msg_id=reply_id if i == 0 else None)
        row.update(batch_key=key, media_group_id=getattr(message, "media_group_id", None), telegram_message_id=getattr(message, "message_id", None))
    store.save()
    from bot.executor_notify import notify_executor_messages
    try:
        async def notify(bot: Bot):
            await notify_executor_messages(bot, order.executor_telegram_id)
        await _with_bot(notify)
    except Exception:
        pass
    return {"delivered": True, "count": len(sent)}


@app.get("/api/manager/orders/{order_id}/executor-chat/files/{message_id}")
async def executor_chat_file(order_id: str, message_id: str, user: WebAppUser = Depends(get_webapp_user)) -> Response:
    order = _executor_chat_order(order_id, user)
    row = next((r for r in store.executor_conversation(order.id) if r.get("id") == message_id), None)
    attachment = (row or {}).get("attachment") or {}
    if not attachment.get("file_id"):
        raise HTTPException(404, "Файл не найден")
    async def load(bot: Bot):
        return await download_telegram_file(bot, attachment["file_id"])
    try:
        data, mime, filename = await _with_bot(load)
    except Exception:
        raise HTTPException(502, "Не удалось скачать файл")
    return Response(content=data, media_type=mime, headers={"Content-Disposition": _content_disposition_filename(attachment.get("name") or filename, inline=False), "Cache-Control": "no-store"})


@app.get("/api/manager/applications/{app_id}")
async def get_application(
    app_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    from bot.manager_panel import accessible
    accessible(store, app, user.telegram_id)
    return _app_item(app, manager_telegram_id=user.telegram_id)


@app.get("/api/manager/applications/{app_id}/messages")
async def get_messages(
    app_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    from bot.manager_panel import accessible
    accessible(store, app, user.telegram_id)
    rows = store.conversation_for_application(app.id, limit=150)
    return {
        "application_id": app.id,
        "id_short": app.id[:8],
        "messages": [_message_item(r, application_id=app.id) for r in rows],
    }


@app.post("/api/manager/applications/{app_id}/messages")
async def post_message(
    app_id: str,
    body: SendMessageIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)

    async def send(bot: Bot) -> dict:
        reply_id = (body.reply_to_msg_id or "").strip() or None
        if reply_id and not store.inbox_row_by_msg_id(app.id, reply_id):
            reply_id = None
        ok, _pushed = await deliver_to_customer(
            bot,
            application_id=app.id,
            customer_id=app.customer_telegram_id,
            manager_id=user.telegram_id,
            text=body.text.strip(),
            reply_to_msg_id=reply_id,
        )
        return {"delivered": ok, "application_id": app.id}

    return await _with_bot(send)


_MAX_MANAGER_UPLOAD = 20 * 1024 * 1024


@app.post("/api/manager/applications/{app_id}/messages/file")
async def post_message_file(
    app_id: str,
    file: UploadFile = File(...),
    caption: str = Form(""),
    reply_to_msg_id: str = Form(""),
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)
    if not settings.bot_token:
        raise HTTPException(500, "BOT_TOKEN не задан")
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Пустой файл")
    if len(raw) > _MAX_MANAGER_UPLOAD:
        raise HTTPException(413, "Файл слишком большой (макс. 20 МБ)")
    filename = (file.filename or "file.bin").strip()[:200] or "file.bin"
    mime = resolve_content_mime(
        raw,
        (file.content_type or "").split(";", 1)[0].strip(),
        filename,
    )

    reply_id = reply_to_msg_id.strip() or None
    if reply_id and not store.inbox_row_by_msg_id(app.id, reply_id):
        reply_id = None

    async def run(bot: Bot) -> dict:
        ok, pushed = await deliver_attachment_to_customer(
            bot,
            application_id=app.id,
            customer_id=app.customer_telegram_id,
            manager_id=user.telegram_id,
            file_bytes=raw,
            filename=filename,
            mime=mime,
            caption=caption.strip(),
            reply_to_msg_id=reply_id,
        )
        if not ok:
            raise HTTPException(502, "Не удалось отправить файл клиенту в Telegram")
        return {"delivered": ok, "pushed": pushed, "application_id": app.id}

    return await _with_bot(run)


_MAX_MANAGER_FILES = 10


@app.post("/api/manager/applications/{app_id}/messages/files")
async def post_message_files(
    app_id: str,
    files: list[UploadFile] = File(...),
    caption: str = Form(""),
    group: str = Form("1"),
    reply_to_msg_id: str = Form(""),
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)
    if not settings.bot_token:
        raise HTTPException(500, "BOT_TOKEN не задан")
    if not files:
        raise HTTPException(400, "Нет файлов")
    if len(files) > _MAX_MANAGER_FILES:
        raise HTTPException(400, f"Не больше {_MAX_MANAGER_FILES} файлов за раз")

    items: list[tuple[bytes, str, str]] = []
    for uf in files:
        raw = await uf.read()
        if not raw:
            raise HTTPException(400, "Пустой файл")
        if len(raw) > _MAX_MANAGER_UPLOAD:
            raise HTTPException(413, "Файл слишком большой (макс. 20 МБ)")
        filename = (uf.filename or "file.bin").strip()[:200] or "file.bin"
        mime = resolve_content_mime(
            raw,
            (uf.content_type or "").split(";", 1)[0].strip(),
            filename,
        )
        items.append((raw, filename, mime))

    group_album = group.strip().lower() not in ("0", "false", "no", "off")
    reply_id = reply_to_msg_id.strip() or None
    if reply_id and not store.inbox_row_by_msg_id(app.id, reply_id):
        reply_id = None

    async def run(bot: Bot) -> dict:
        ok, pushed = await deliver_attachments_batch(
            bot,
            application_id=app.id,
            customer_id=app.customer_telegram_id,
            manager_id=user.telegram_id,
            items=items,
            caption=caption.strip(),
            group=group_album,
            reply_to_msg_id=reply_id,
        )
        if not ok:
            raise HTTPException(502, "Не удалось отправить файлы клиенту в Telegram")
        return {
            "delivered": ok,
            "pushed": pushed,
            "application_id": app.id,
            "count": len(items),
            "grouped": group_album and len(items) > 1,
        }

    return await _with_bot(run)


@app.post("/api/manager/applications/{app_id}/quote")
async def post_quote(
    app_id: str,
    body: QuoteIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    from services.crm.modules.applications.quoting import set_quote

    stages = (
        [stage.model_dump() for stage in body.payment_stages]
        if body.payment_stages is not None
        else None
    )
    return call_domain(
        set_quote, store, app_id, user.telegram_id,
        price_rub=body.price_rub, payment_requisites=body.payment_requisites,
        payment_stages=stages,
    )


@app.post("/api/manager/applications/{app_id}/payment-form")
async def post_payment_form(
    app_id: str,
    body: QuoteIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    from services.crm.modules.applications.quoting import update_payment_form
    from bot.manager_presenters import application_item

    result = call_domain(
        update_payment_form, store, app_id, user.telegram_id,
        price_rub=body.price_rub, payment_requisites=body.payment_requisites,
    )
    app = store.applications.get(result["application_id"])
    if app:
        result["application"] = application_item(store, app, manager_telegram_id=user.telegram_id)
    return result


async def _with_bot(coro):
    from bot.bot_client import with_bot
    return await with_bot(coro)


@app.post("/api/manager/applications/{app_id}/claim")
async def post_claim(
    app_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")

    ok, err = application_lifecycle.claim_application(store, app.id, user.telegram_id)
    if not ok:
        if err == "TASK_ALREADY_CLAIMED":
            who = store.application_claimed_by(app.id)
            raise HTTPException(409, f"Заявку взял менеджер tg:{who}" if who else _CLAIM_ERR.get(err, "Не удалось взять"))
        raise HTTPException(400, _CLAIM_ERR.get(err or "", "Не удалось взять"))
    fresh = store.applications.get(app.id)
    return {
        "claimed": True,
        "application": _app_item(fresh or app, manager_telegram_id=user.telegram_id),
    }


@app.post("/api/manager/applications/{app_id}/complete")
async def post_complete(app_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    call_domain(application_lifecycle.terminalize_application, store, app.id, user.telegram_id, "closed")
    return {"status": "closed", "application_id": app.id}


@app.post("/api/manager/applications/{app_id}/refuse")
async def post_refuse(app_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    call_domain(application_lifecycle.terminalize_application, store, app.id, user.telegram_id, "cancelled")
    return {"status": "cancelled", "application_id": app.id}


@app.post("/api/manager/applications/{app_id}/payment/confirm")
async def post_payment_confirm(
    app_id: str,
    body: ConfirmPaymentIn = ConfirmPaymentIn(),
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    from bot.manager_finance_service import confirm_application_payment

    return await call_domain_async(confirm_application_payment, store, app_id, body, user)


@app.post("/api/manager/applications/{app_id}/payment/reject")
async def post_payment_reject(
    app_id: str,
    body: RejectPaymentIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    from bot.manager_finance_service import reject_application_payment

    return await call_domain_async(reject_application_payment, store, app_id, body, user)


@app.get("/api/manager/applications/{app_id}/files")
async def list_application_files(
    app_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    _ = user
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    from bot.manager_panel import accessible
    accessible(store, app, user.telegram_id)
    files = application_files(app.id)
    for f in files:
        f["content_url"] = (
            f"/api/manager/applications/{app.id}/files/{f['file_id']}/content"
        )
    return {"application_id": app.id, "files": files}


@app.get("/api/manager/applications/{app_id}/files/{file_id}/download-url")
async def get_application_file_download_url(
    app_id: str,
    file_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    from bot.manager_panel import accessible
    accessible(store, app, user.telegram_id)
    if not file_belongs_to_application(app.id, file_id):
        raise HTTPException(404, "Файл не найден в этой заявке")
    token = make_file_download_token(user.telegram_id, app.id, file_id)
    display = attachment_display_filename(app.id, file_id)
    url = (
        f"/api/manager/applications/{app.id}/files/{file_id}/content"
        f"?download=1&dl={token}"
    )
    browser = (
        f"/api/manager/applications/{app.id}/files/{file_id}/browser-download"
        f"?dl={token}&name={quote(display)}"
    )
    return {"url": url, "browser_url": browser, "filename": display}


@app.get("/api/manager/applications/{app_id}/files/{file_id}/browser-download")
async def browser_download_file_page(
    app_id: str,
    file_id: str,
    request: Request,
) -> HTMLResponse:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    if not file_belongs_to_application(app.id, file_id):
        raise HTTPException(404, "Файл не найден в этой заявке")
    download_user = _user_for_file_download(request, app.id, file_id)
    from bot.manager_panel import accessible
    accessible(store, app, download_user.telegram_id)
    dl = (request.query_params.get("dl") or "").strip()
    default_name = (
        (request.query_params.get("name") or "").strip()
        or attachment_display_filename(app.id, file_id)
    )[:200]
    content_path = (
        f"/api/manager/applications/{app.id}/files/{file_id}/content"
        f"?download=1&dl={quote(dl, safe='.-_')}"
    )
    html = _browser_download_html(content_path, default_name)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/api/manager/applications/{app_id}/files/{file_id}/xlsx-preview")
async def get_application_file_xlsx_preview(
    app_id: str,
    file_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    from bot.manager_panel import accessible
    accessible(store, app, user.telegram_id)
    if not file_belongs_to_application(app.id, file_id):
        raise HTTPException(404, "Файл не найден в этой заявке")
    if not settings.bot_token:
        raise HTTPException(500, "BOT_TOKEN не задан")

    async def load(bot: Bot) -> dict:
        try:
            data, mime, _filename = await download_telegram_file(bot, file_id)
        except ValueError:
            raise HTTPException(404, "Файл недоступен в Telegram")
        except Exception:
            raise HTTPException(502, "Не удалось скачать файл из Telegram")
        name_lower = attachment_display_filename(app.id, file_id).lower()
        is_xlsx = name_lower.endswith(".xlsx") or mime in (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.ms-excel",
        )
        if not is_xlsx or not data.startswith(b"PK"):
            raise HTTPException(400, "Это не файл Excel (.xlsx)")
        try:
            html, sheet_name, sheet_count = xlsx_preview_html(data)
        except Exception:
            raise HTTPException(422, "Не удалось разобрать таблицу Excel")
        return {
            "html": html,
            "sheet_name": sheet_name,
            "sheet_count": sheet_count,
        }

    return await _with_bot(load)


@app.get("/api/manager/applications/{app_id}/files/{file_id}/content")
async def get_application_file_content(
    app_id: str,
    file_id: str,
    request: Request,
) -> Response:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    if not file_belongs_to_application(app.id, file_id):
        raise HTTPException(404, "Файл не найден в этой заявке")
    download_user = _user_for_file_download(request, app.id, file_id, app=app)
    from bot.manager_panel import accessible
    if download_user.telegram_id != app.customer_telegram_id or is_manager(download_user.telegram_id):
        accessible(store, app, download_user.telegram_id)
    from bot.audit import record_file_access

    record_file_access(
        store,
        actor_id=download_user.telegram_id,
        actor_role=store.get_role(download_user.telegram_id) or "",
        file_id=file_id,
        application_id=app.id,
        order_id=(order.id if (order := store.order_for_application(app.id)) else ""),
        action="download",
        source="manager_webapp",
    )
    from bot.file_service_client import FileServiceError, fetch_original, ufs_enabled
    from bot.ufs_file_ref import resolve_ufs_version_for_application_file, ufs_version_from_file_id

    ufs_version = resolve_ufs_version_for_application_file(app, file_id)
    if ufs_enabled() and ufs_version:
        try:
            data, mime = await asyncio.to_thread(fetch_original, ufs_version, app.id)
        except FileServiceError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        return _application_file_response(app.id, file_id, data, mime, "", request)

    if ufs_enabled() and ufs_version_from_file_id(file_id):
        raise HTTPException(403, "Файл недоступен до завершения проверки UFS")

    if not settings.bot_token:
        raise HTTPException(500, "BOT_TOKEN не задан")

    async def load(bot: Bot) -> Response:
        try:
            data, mime, filename = await download_telegram_file(bot, file_id)
        except ValueError:
            raise HTTPException(404, "Файл недоступен в Telegram")
        except Exception:
            raise HTTPException(502, "Не удалось скачать файл из Telegram")
        head = data.lstrip()[:32].lower()
        if head.startswith(b"<!doctype") or head.startswith(b"<html"):
            raise HTTPException(
                502,
                "Вместо файла пришла HTML-страница (часто предупреждение ngrok). "
                "Используйте «Скачать» в панели — откроется вкладка со служебной страницей.",
            )
        if mime == "application/pdf" and not data.startswith(b"%PDF-"):
            raise HTTPException(502, "Файл PDF повреждён или пришёл не с сервера")
        return _application_file_response(app.id, file_id, data, mime, filename, request)

    return await _with_bot(load)


from bot.webapp_pages_api import router as webapp_pages_router
from bot.webapp_customer_api import router as webapp_customer_router
from bot.admin_panel_api import router as admin_panel_router
from bot.admin_files_api import router as admin_files_router
from bot.acquisition_survey_api import router as acquisition_survey_router
from bot.owner_access_api import router as owner_access_router
from bot.superuser_api import public_router as owner_public_router
from bot.superuser_api import router as owner_router
from bot.manager_handoffs_api import router as manager_handoffs_router
from bot.manager_panel_api import router as manager_panel_router
from bot.manager_files_api import router as manager_files_router
from bot.ufs_admin_api import router as ufs_admin_router

app.include_router(template_router)
app.include_router(webapp_pages_router)
app.include_router(webapp_customer_router)
app.include_router(admin_panel_router)
app.include_router(admin_files_router)
app.include_router(acquisition_survey_router)
app.include_router(owner_access_router)
app.include_router(owner_router)
app.include_router(owner_public_router)
app.include_router(manager_handoffs_router)
app.include_router(manager_panel_router)
app.include_router(manager_files_router)
app.include_router(ufs_admin_router)
from bot.manager_material_links import router as material_links_router
app.include_router(material_links_router)
app.mount("/manager-static", StaticFiles(directory=WEBAPP_DIR.parent / "manager"), name="manager_panel_static")
app.mount("/shared-static", StaticFiles(directory=WEBAPP_DIR.parent / "shared"), name="shared_static")
ADMIN_DIR = WEBAPP_DIR.parent / "admin"
if ADMIN_DIR.is_dir():
    app.mount("/admin-static", StaticFiles(directory=ADMIN_DIR), name="admin_panel_static")
OWNER_DIR = WEBAPP_DIR.parent / "superuser"
if OWNER_DIR.is_dir():
    app.mount("/owner-static", StaticFiles(directory=OWNER_DIR), name="owner_panel_static")

# /static/customer — раньше общего /static (иначе 404 на app.js у заказчика)
if CUSTOMER_PAYMENT_DIR.is_dir():
    app.mount(
        "/static/customer",
        StaticFiles(directory=CUSTOMER_PAYMENT_DIR),
        name="customer_static",
    )
if WEBAPP_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=WEBAPP_DIR), name="static")

from bot.manager_workspace_api import router as manager_workspace_router
app.include_router(manager_workspace_router)
from bot.contract_api import router as contract_router
app.include_router(contract_router)

from bot.internal_api import router as internal_router
app.include_router(internal_router)

from bot.health_api import router as health_router
app.include_router(health_router)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    from bot.observability import REQUEST_ID, TRACE_ID, add_metric, clean_id

    rid = clean_id(request.headers.get("X-Request-Id"))
    tid = clean_id(request.headers.get("X-Trace-Id"))
    rid_token = REQUEST_ID.set(rid)
    tid_token = TRACE_ID.set(tid)
    try:
        response = await call_next(request)
    finally:
        REQUEST_ID.reset(rid_token)
        TRACE_ID.reset(tid_token)
    response.headers["X-Request-Id"] = rid
    response.headers["X-Trace-Id"] = tid
    add_metric("http_requests_total", status_class=f"{response.status_code // 100}xx")
    return response


from bot.executor_payments_webapp import router as executor_payments_router, WEB_DIR as EXECUTOR_PAYMENTS_DIR
app.include_router(executor_payments_router)
app.mount("/executor-payments-static", StaticFiles(directory=EXECUTOR_PAYMENTS_DIR), name="executor_payments_static")


def _application_file_response(app_id, file_id, data, mime, filename, request):
    display = attachment_display_filename(app_id, file_id, filename, mime)
    inline = request.query_params.get("download") != "1" and (
        mime.startswith("image/") or mime.startswith("video/") or mime == "application/pdf"
    )
    return Response(content=data, media_type=mime, headers={
        "Content-Disposition": _content_disposition_filename(display, inline=inline),
        "Cache-Control": "private, max-age=1800",
        "Content-Length": str(len(data)),
    })

from bot.telegram_ingress_api import router as telegram_ingress_router
app.include_router(telegram_ingress_router)
