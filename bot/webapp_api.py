"""HTTP API для Telegram Mini App менеджера."""

from __future__ import annotations

import hashlib
import json
import asyncio
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from aiogram import Bot
from aiogram.types import BufferedInputFile, InputMediaDocument, InputMediaPhoto

from bot.bot_client import make_bot
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from bot.config import settings
from bot.application_status import application_status_key, application_status_label
from bot.formatting import order_status_label, status_label
from bot.manager_chat import (
    deliver_attachment_to_customer,
    deliver_attachments_batch,
    deliver_to_customer,
    resolve_content_mime,
)
from bot.storage import store, utc_now_iso
from bot.file_download_token import make_file_download_token, verify_file_download_token
from bot.webapp_auth import (
    WebAppUser,
    dev_customer_from_headers,
    dev_user_from_headers,
    is_customer,
    is_manager,
    parse_init_data,
)
from bot.customer_payment_view import customer_payment_payload
from bot.payment_schedule import schedule_summary
from bot.customer_payment_report import finalize_payment_report, make_receipt_record
from bot.payment_receipt_util import (
    make_receipt_bundle,
    receipt_file_entries,
    receipt_summary_name,
)
from bot.payment_receipt_upload import store_receipt_in_telegram
from bot.customer_limits import attachment_too_large
from bot.webapp_inbox import (
    ATTENTION_LABEL,
    action_hint,
    manager_attention_applications,
)
from bot.webapp_files import (
    application_files,
    attachment_display_filename,
    download_telegram_file,
    file_belongs_to_application,
    message_attachment_name,
)
from bot.xlsx_preview import xlsx_preview_html
from bot.webapp_manager_actions import (
    advance_order_step as action_advance_order,
    claim_application as action_claim,
    claim_order as action_claim_order,
    complete_application as action_complete,
    complete_order as action_complete_order,
    confirm_payment as action_confirm_payment,
    refuse_application as action_refuse,
    refuse_order as action_refuse_order,
    reject_payment as action_reject_payment,
)
from bot.message_templates import (
    delete_message_template,
    list_message_templates,
    reorder_message_templates,
    upsert_message_template,
)
from bot.requisites_templates import delete_template, list_templates, upsert_template
from bot.webapp_order_inbox import (
    ORDER_ATTENTION_LABEL,
    manager_attention_orders,
    order_action_hint,
    order_next_action,
)

WEBAPP_DIR = Path(__file__).resolve().parent.parent / "webapp" / "manager"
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
    from bot.config import settings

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
    if settings.webapp_dev_bypass and not settings.webapp_production:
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
    cached = _API_IDEMPOTENCY.get(cache_key)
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
    if len(_API_IDEMPOTENCY) >= 512:
        for stale_key in list(_API_IDEMPOTENCY)[:128]:
            _API_IDEMPOTENCY.pop(stale_key, None)
    _API_IDEMPOTENCY[cache_key] = (response.status_code, body, media_type, actor_meta)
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


_API_CONTRACT_ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    409: "CONFLICT",
    410: "GONE",
    413: "PAYLOAD_TOO_LARGE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
}


@app.exception_handler(StarletteHTTPException)
async def api_contract_http_error(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/api/v1"):
        return JSONResponse(
            {
                "success": False,
                "data": None,
                "error": {
                    "code": _API_CONTRACT_ERROR_CODES.get(exc.status_code, f"HTTP_{exc.status_code}"),
                    "message": str(exc.detail),
                },
            },
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )
    return JSONResponse(
        {"detail": exc.detail},
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def api_contract_validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.startswith("/api/v1"):
        details = [
            {"loc": list(error.get("loc") or []), "msg": error.get("msg"), "type": error.get("type")}
            for error in exc.errors()
        ]
        return JSONResponse(
            {
                "success": False,
                "data": None,
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Проверьте параметры запроса",
                    "details": details,
                },
            },
            status_code=422,
        )
    return await request_validation_exception_handler(request, exc)


@app.middleware("http")
async def webapp_http_middleware(request: Request, call_next):
    import time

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


def _init_data_from_request(request: Request) -> str | None:
    from bot.config import settings

    auth = (request.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("tma "):
        raw = auth[4:].strip()
        if raw:
            return raw
    header = request.headers.get("X-Telegram-Init-Data") or request.headers.get("x-telegram-init-data")
    if header:
        return header
    if settings.webapp_production and request.query_params.get("tgWebAppData"):
        return None
    return request.query_params.get("tgWebAppData")


async def get_customer_webapp_user(request: Request) -> WebAppUser:
    dev = dev_customer_from_headers(dict(request.headers))
    if dev:
        return dev
    init_data = _init_data_from_request(request)
    if not init_data:
        raise HTTPException(
            status_code=401,
            detail="Нет initData — закройте экран и откройте снова кнопкой «💳 Оплатить» в боте.",
        )
    user = parse_init_data(init_data)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="initData не прошёл проверку — /start в боте и снова «Оплатить».",
        )
    if not is_customer(user.telegram_id):
        raise HTTPException(status_code=403, detail="Доступ только для заказчика.")
    return user


async def get_webapp_user(request: Request) -> WebAppUser:
    dev = dev_user_from_headers(dict(request.headers))
    if dev:
        return dev
    init_data = _init_data_from_request(request)
    if not init_data:
        raise HTTPException(
            status_code=401,
            detail="Нет initData — закройте панель и откройте снова кнопкой «📱 Панель» в боте (не по ссылке ngrok в браузере).",
        )
    user = parse_init_data(init_data)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="initData не прошёл проверку — /start в боте и снова «📱 Панель» (тот же аккаунт менеджера).",
        )
    if not is_manager(user.telegram_id):
        raise HTTPException(status_code=403, detail="Доступ только для менеджера.")
    return user


def _user_for_file_download(request: Request, app_id: str, file_id: str) -> WebAppUser:
    """Авторизация файла: initData (заголовки/параметр) или краткоживущий ?dl=."""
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
        if uid is not None and is_manager(uid):
            return WebAppUser(telegram_id=uid, username=None)
        raise HTTPException(
            status_code=401,
            detail="Ссылка для скачивания устарела — закройте панель и нажмите «Скачать» снова.",
        )
    raise HTTPException(
        status_code=401,
        detail="Нет initData — закройте панель и откройте снова кнопкой «📱 Панель» в боте (не по ссылке ngrok в браузере).",
    )


def _content_disposition_filename(filename: str, *, inline: bool) -> str:
    safe = filename.replace('"', "'").replace("\r", "").replace("\n", "").strip()
    disp = "inline" if inline else "attachment"
    ascii_name = safe.encode("ascii", "ignore").decode() or "download"
    if ascii_name != safe:
        return f"{disp}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(safe)}"
    return f'{disp}; filename="{safe}"'


def _browser_download_html(content_path: str, default_name: str) -> str:
    url_js = json.dumps(content_path, ensure_ascii=False)
    name_js = json.dumps(default_name, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Скачивание</title>
<style>
html {{ background: #1a1d29; }}
body {{ font-family: system-ui, sans-serif; background: #1a1d29; color: #e8e8ef; margin: 2rem; min-height: 100vh; }}
p {{ max-width: 28rem; line-height: 1.5; }}
</style>
</head>
<body>
<p id="status">Скачивание файла…</p>
<script>
(function () {{
  const url = {url_js};
  const defaultName = {name_js};
  const extra = {{ "ngrok-skip-browser-warning": "1" }};
  fetch(url, {{ headers: extra, credentials: "same-origin" }})
  .then(async (res) => {{
    const ct = (res.headers.get("content-type") || "").toLowerCase();
    if (!res.ok || ct.includes("application/json")) {{
      const txt = await res.text().catch(() => "");
      try {{
        const data = JSON.parse(txt);
        if (data && data.detail) throw new Error(data.detail);
      }} catch (err) {{
        if (err && err.message && err.message !== "[object Object]")
          throw err;
      }}
      throw new Error(
        txt.slice(0, 240) || "Файл не получен (закройте панель и нажмите «Скачать» снова)"
      );
    }}
      const cd = res.headers.get("Content-Disposition") || "";
      let fn = defaultName;
      const star = cd.match(/filename\\*=UTF-8''([^;]+)/i);
      const plain = cd.match(/filename="([^"]+)"/i);
      if (star) fn = decodeURIComponent(star[1]);
      else if (plain) fn = plain[1];
      const blob = await res.blob();
      if (blob.size < 48) throw new Error("Пустой или слишком короткий ответ");
      if (blob.size < 4096) {{
        const head = (await blob.slice(0, 96).text()).trim();
        if (head.startsWith("{{")) {{
          try {{
            const data = JSON.parse(head);
            throw new Error(data.detail || "Вместо файла пришла ошибка сервера");
          }} catch (parseErr) {{
            if (parseErr && parseErr.message) throw parseErr;
          }}
        }}
      }}
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = fn || defaultName;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => {{
        URL.revokeObjectURL(a.href);
        try {{
          window.close();
        }} catch (_) {{
          /* ignore */
        }}
        setTimeout(() => {{
          const el = document.getElementById("status");
          if (!el) return;
          if (typeof window.closed !== "boolean" || !window.closed) {{
            el.textContent =
              "Готово — файл в «Загрузках». Можно закрыть вкладку.";
          }}
        }}, 450);
      }}, 900);
    }})
    .catch((e) => {{
      document.getElementById("status").textContent =
        "Не удалось скачать: " + (e && e.message ? e.message : e);
    }});
}})();
</script>
</body>
</html>"""


class SendMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    reply_to_msg_id: str | None = Field(default=None, max_length=32)


class PaymentStageIn(BaseModel):
    description: str = Field(min_length=1, max_length=1000)
    amount_rub: int = Field(gt=0, lt=50_000_000)


class QuoteIn(BaseModel):
    price_rub: int = Field(gt=0, lt=50_000_000)
    payment_requisites: str = Field(min_length=3, max_length=2000)
    payment_stages: list[PaymentStageIn] | None = None


class RequisitesTemplateIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=3, max_length=2000)


class MessageTemplateIn(BaseModel):
    title: str = Field(min_length=1, max_length=40)
    body: str = Field(min_length=1, max_length=4000)


class TemplateOrderIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=80)


class RejectPaymentIn(BaseModel):
    note: str = Field(default="", max_length=500)
    receipt_version: str = ""


class ConfirmPaymentIn(BaseModel):
    receipt_version: str = ""
    actual_amount: int | None = Field(default=None, alias="actualAmount")
    bank_confirmed: bool | None = Field(default=None, alias="bankConfirmed")
    manager_comment: str = Field(default="", alias="managerComment")

    model_config = {"populate_by_name": True}


class CustomerCommentIn(BaseModel):
    comment: str = Field(default="", max_length=2000)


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


def _queue_by_application() -> dict[str, dict]:
    """Один проход queue_items() на весь HTTP-запрос списка."""
    return {
        it["application_id"]: it
        for it in store.queue_items()
        if it.get("kind") == "application" and it.get("application_id")
    }


def _app_item(
    a,
    *,
    manager_telegram_id: int,
    attention_kind: str | None = None,
    queue_by_app: dict[str, dict] | None = None,
) -> dict:
    if queue_by_app is not None:
        entry = queue_by_app.get(a.id) or {}
    else:
        entry = store.application_queue_entry(a.id) or {}
    msgs = store.client_messages_for_app(a.id)
    last_client_at = (msgs[-1].get("at") or "") if msgs else ""
    preview = (entry.get("preview") or "").strip()
    if not preview and msgs:
        preview = msgs[-1]["text"][:80]
    claimed = store.application_claimed_by(a.id)
    can_act, act_tip = store.manager_may_act_on_application(a.id, manager_telegram_id)
    open_tasks = store.open_tasks_for_entity(a.id)
    receipt = a.payment_receipt if isinstance(a.payment_receipt, dict) else None
    order = store.order_for_application(a.id)
    order_allowed = bool(order and store.manager_may_act_on_order(order.id, manager_telegram_id)[0])
    return {
        "entity": "application",
        "id": a.id,
        "application_id": a.id,
        "order_id": order.id if order_allowed else None,
        "executor_telegram_id": order.executor_telegram_id if order_allowed else None,
        "id_short": a.id[:8],
        "display_id": a.customer_number or a.id[:8],
        "customer_number": a.customer_number,
        "order_number": getattr(order, "number", "") if order else "",
        "work_type": a.work_type_name,
        "work_type_code": a.work_type_code,
        "topic": a.topic,
        "description": (a.description or "")[:300],
        "status": a.status,
        "status_key": application_status_key(a),
        "status_label": application_status_label(a),
        "needs_awaiting_transfer": (
            a.status == "awaiting_payment"
            and not store.has_open_payment_verify(a.id)
            and bool(a.price_rub)
            and bool((a.payment_requisites or "").strip())
        ),
        "needs_payment_setup": a.status == "awaiting_price"
        or (
            a.status == "awaiting_payment"
            and not store.has_open_payment_verify(a.id)
            and (
                not a.price_rub
                or not (a.payment_requisites or "").strip()
            )
        ),
        "customer_label": f"Заказчик {a.customer_number or '#' + a.id[:8]}",
        "parts_count": a.parts_count,
        "discipline": a.discipline,
        "customer_deadline_at": a.customer_deadline_at,
        "work_details": a.work_details,
        "client_message_count": len(msgs),
        "last_preview": preview or "—",
        "queue_badges": list(entry.get("badges") or []),
        "needs_price": a.status == "awaiting_price",
        "needs_payment_form": (
            a.status == "awaiting_payment"
            and not store.has_open_payment_verify(a.id)
            and not a.payment_stages
        ),
        "needs_payment_verify": store.has_open_payment_verify(a.id),
        "claimed_by": claimed,
        "claimed_by_me": claimed == manager_telegram_id,
        "claimed_by_other": claimed is not None and claimed != manager_telegram_id,
        "is_unclaimed": claimed is None,
        "can_claim": claimed is None and bool(open_tasks),
        "can_act": can_act,
        "act_tip": act_tip,
        "created_at": a.created_at or "",
        "customer_telegram_id": a.customer_telegram_id,
        "payment_receipt_name": receipt_summary_name(receipt),
        "payment_receipt_version": a.payment_receipt_version,
        "payment_receipt_primary_name": (
            receipt_file_entries(receipt)[0].get("name")
            if receipt and receipt_file_entries(receipt)
            else None
        ),
        "payment_receipt_file_id": (receipt or {}).get("file_id") if receipt else None,
        "payment_receipt_kind": (receipt or {}).get("kind") if receipt else None,
        "payment_receipt_count": len(receipt_file_entries(receipt)) if receipt else 0,
        "payment_receipt_files": [
            {
                "file_id": pr["file_id"],
                "kind": pr.get("kind", "file"),
                "name": str(pr.get("name") or "чек"),
                "content_url": f"/api/manager/applications/{a.id}/files/{pr['file_id']}/content",
            }
            for pr in receipt_file_entries(receipt)
        ],
        "price_rub": a.amount_due(),
        "amount_due": a.amount_due(),
        "total_price_rub": a.price_rub,
        "payment_stages": a.payment_stages,
        "payment_schedule": a.payment_schedule,
        "payment_schedule_summary": schedule_summary(a),
        "schedule_mode": a.schedule_mode,
        "quote_status": a.status,
        "quote_sent_at": a.quote_sent_at,
        "quote_accepted_at": a.quote_accepted_at,
        "quote_acceptance_required": a.quote_acceptance_required,
        "quote_snapshot": a.quote_snapshot,
        "current_stage": a.current_stage,
        "payment_requisites": (a.payment_requisites or "").strip() or None,
        "attachments_count": len(a.draft_attachments or []),
        "last_client_at": last_client_at,
        "action_hint": action_hint(a, manager_telegram_id=manager_telegram_id, can_act=can_act),
        "attention_kind": attention_kind,
        "attention_label": ATTENTION_LABEL.get(attention_kind or "", "") if attention_kind else "",
        "can_refuse": can_act
        and a.status in store._MANAGER_MAY_REFUSE_STATUSES
        and a.status not in store._TERMINAL_APP_STATUSES,
        "can_complete": can_act
        and a.status in store._MANAGER_MAY_COMPLETE_STATUSES
        and a.status not in store._TERMINAL_APP_STATUSES,
        "refuse_tip": (
            "Отказ — пока заявка ждёт цену или оплату (до начала работы)."
            if a.status not in store._MANAGER_MAY_REFUSE_STATUSES
            else (act_tip or "")
        ),
        "complete_tip": (
            "Завершить можно только после подтверждения оплаты (в работе)."
            if a.status not in store._MANAGER_MAY_COMPLETE_STATUSES
            else (act_tip or "")
        ),
        "payment_reject_history": [
            {
                "at": h.get("at") or "",
                "note": h.get("note") or "",
                "customer_text": h.get("customer_text") or h.get("note") or "",
            }
            for h in (a.payment_reject_history or [])[-8:]
        ],
    }


def _order_item(
    o,
    *,
    manager_telegram_id: int,
    attention_kind: str | None = None,
) -> dict:
    entry = store.order_queue_entry(o.id) or {}
    app = store.applications.get(o.application_id)
    msgs = store.client_messages_for_app(o.application_id) if app else []
    last_client_at = (msgs[-1].get("at") or "") if msgs else ""
    preview = (entry.get("preview") or "").strip()
    if not preview and msgs:
        preview = msgs[-1]["text"][:80]
    claimed = store.order_claimed_by(o.id)
    can_act, act_tip = store.manager_may_act_on_order(o.id, manager_telegram_id)
    open_tasks = [
        t
        for t in store.open_tasks_for_entity(o.id)
        if t.entity_type == "order"
    ]
    next_action, next_label = order_next_action(o, can_act=can_act)
    submissions = store.submissions_for_order(o.id)
    latest = submissions[-1] if submissions else None
    work_file_count = len((latest or {}).get("files") or [])
    work_delivered_count = len({i for i in (latest or {}).get("customer_delivered_indices", []) if isinstance(i, int) and 0 <= i < work_file_count})
    work_delivery_label = None
    if o.status == "quality_accepted" and work_delivered_count:
        work_delivery_label = "Файлы переданы заказчику" if work_delivered_count == work_file_count else "Часть файлов передана заказчику"
    payout = next((p for p in store.executor_payouts if p.get("order_id") == o.id), None) if can_act else None
    return {
        "entity": "order",
        "id": o.id,
        "application_id": o.application_id,
        "id_short": o.id[:8],
        "work_type": o.work_type_name,
        "topic": o.topic,
        "description": (o.description or "")[:300],
        "status": o.status,
        "status_label": work_delivery_label or order_status_label(o.status),
        "customer_label": f"Заказчик · заказ #{o.id[:8]}",
        "parts_count": o.parts_count,
        "payment_stages": app.payment_stages if app else [],
        "current_stage": app.current_stage if app else 0,
        "discipline": app.discipline if app else "",
        "customer_deadline_at": app.customer_deadline_at if app else None,
        "work_details": app.work_details if app else {},
        "client_message_count": len(msgs),
        "last_preview": preview or "—",
        "queue_badges": list(entry.get("badges") or []),
        "needs_price": False,
        "needs_payment_verify": False,
        "claimed_by": claimed,
        "claimed_by_me": claimed == manager_telegram_id,
        "claimed_by_other": claimed is not None and claimed != manager_telegram_id,
        "is_unclaimed": False,
        "can_claim": False,
        "can_act": can_act,
        "act_tip": act_tip,
        "created_at": o.created_at or "",
        "customer_telegram_id": o.customer_telegram_id,
        "manager_telegram_id": o.manager_telegram_id,
        "executor_telegram_id": o.executor_telegram_id,
        "payout": ({"status": payout.get("status"), "amount_kopecks": payout.get("amount_kopecks"), "requisites": payout.get("requisites") if payout.get("status") in ("requisites_confirmed", "paid") else None, "has_receipt": bool(payout.get("receipt")), "receipt_pending": bool(payout.get("receipt_pending")), "paid_at": payout.get("paid_at"), "draft_version": (payout.get("receipt_draft") or {}).get("version"), "has_draft": bool(payout.get("receipt_draft"))} if payout else None),
        "disputes": o.disputes if can_act else [],
        "reassignment_reason": o.reassignment_reason if can_act else "",
        "executor_accepted_at": o.executor_accepted_at,
        "executor_acceptance_unread": bool(o.executor_accepted_at and not o.executor_acceptance_seen),
        "executor_unread": sum(1 for m in store.executor_conversation(o.id) if m.get("sender") == "executor" and not m.get("manager_read")),
        "executor_last_message_at": (store.executor_conversation(o.id)[-1].get("at") if store.executor_conversation(o.id) else None),
        "deadline_at": o.deadline_at,
        "work_submissions_count": len(submissions),
        "work_file_count": work_file_count,
        "work_delivered_count": work_delivered_count,
        "payment_receipt_name": None,
        "payment_receipt_file_id": None,
        "payment_receipt_kind": None,
        "attachments_count": len(app.draft_attachments or []) if app else 0,
        "last_client_at": last_client_at,
        "action_hint": order_action_hint(
            o, manager_telegram_id=manager_telegram_id, can_act=can_act
        ),
        "attention_kind": attention_kind,
        "attention_label": ORDER_ATTENTION_LABEL.get(attention_kind or "", "")
        if attention_kind
        else "",
        "can_refuse": can_act
        and o.status in store._ORDER_MAY_REFUSE_STATUSES
        and o.status not in store._TERMINAL_ORDER_STATUSES,
        "can_complete": can_act
        and o.status in store._ORDER_MAY_CLOSE_STATUSES
        and o.status not in store._TERMINAL_ORDER_STATUSES,
        "refuse_tip": (
            "Отмена — только пока заказ ждёт исполнителя."
            if o.status not in store._ORDER_MAY_REFUSE_STATUSES
            else (act_tip or "")
        ),
        "complete_tip": (
            "Закрыть можно только после выдачи работы клиенту."
            if o.status not in store._ORDER_MAY_CLOSE_STATUSES
            else (act_tip or "")
        ),
        "order_next_action": next_action,
        "order_next_label": next_label,
        "is_archived": o.status in store._TERMINAL_ORDER_STATUSES,
        "archive_outcome": (
            "success"
            if o.status == "closed"
            else ("refused" if o.status == "cancelled" else None)
        ),
    }


def _app_item_from_queue(
    it: dict,
    *,
    manager_telegram_id: int,
    queue_by_app: dict[str, dict] | None = None,
) -> dict:
    app = store.applications.get(it["application_id"])
    if not app:
        return {
            "id": it["application_id"],
            "id_short": it["application_id"][:8],
            "work_type": it.get("work_type", ""),
            "topic": it.get("topic", ""),
            "status": it.get("status", ""),
            "status_label": status_label(it.get("status", "")),
            "last_preview": (it.get("preview") or "—")[:80],
            "queue_badges": list(it.get("badges") or []),
        }
    base = _app_item(
        app,
        manager_telegram_id=manager_telegram_id,
        queue_by_app=queue_by_app,
    )
    if it.get("badges"):
        base["queue_badges"] = list(it["badges"])
    if it.get("preview"):
        base["last_preview"] = it["preview"][:80]
    return base


def _is_system_event_message(m: dict) -> bool:
    if m.get("who") != "manager":
        return False
    if m.get("label") == "цена":
        return True
    text = (m.get("text") or "").strip().lower()
    if not text:
        return False
    if m.get("content_kind") == "payment_reject":
        return True
    markers = (
        "оплата подтверждена",
        "оплата не подтверждена",
        "согласована цена",
        "оплату не подтверждена",
        "заявка в работе",
        "заявка закрыта",
    )
    return any(mk in text for mk in markers)


def _message_item(m: dict, *, application_id: str) -> dict:
    kind = m.get("content_kind", "text")
    item = {
        "who": m.get("who", "client"),
        "label": m.get("label", ""),
        "text": m.get("text", ""),
        "at": m.get("at", ""),
        "manager_telegram_id": m.get("manager_telegram_id"),
        "content_kind": kind,
        "is_system": _is_system_event_message(m),
    }
    fid = m.get("file_id")
    if fid:
        app = store.applications.get(application_id)
        item["file_id"] = fid
        item["file_name"] = message_attachment_name(m, app)
        item["content_url"] = (
            f"/api/manager/applications/{application_id}/files/{fid}/content"
        )
    if m.get("msg_id"):
        item["msg_id"] = m["msg_id"]
    if m.get("reply_to_msg_id"):
        item["reply_to_msg_id"] = m["reply_to_msg_id"]
    if m.get("reply_to"):
        item["reply_to"] = m["reply_to"]
    return item


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"ok": "1"}


@app.get("/api/webapp-config")
async def webapp_config() -> dict:
    mids = sorted(settings.manager_ids())
    return {
        "dev_bypass": settings.webapp_dev_bypass,
        "dev_manager_id": mids[0] if settings.webapp_dev_bypass and mids else None,
        "payment_requisites_template": (settings.payment_requisites_template or "").strip(),
    }


@app.get("/api/manager/me")
async def manager_me(user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return {
        "telegram_id": user.telegram_id,
        "username": user.username,
        "panel_url": (settings.webapp_public_url or "").strip() or None,
    }


@app.get("/api/manager/requisites-templates")
async def get_requisites_templates(
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    rows = list_templates(store, user.telegram_id)
    return {"templates": rows}


@app.post("/api/manager/requisites-templates")
async def post_requisites_template(
    body: RequisitesTemplateIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    row = upsert_template(
        store,
        user.telegram_id,
        template_id=None,
        title=body.title,
        body=body.body,
    )
    return {"template": row}


@app.put("/api/manager/requisites-templates/{template_id}")
async def put_requisites_template(
    template_id: str,
    body: RequisitesTemplateIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    row = upsert_template(
        store,
        user.telegram_id,
        template_id=template_id,
        title=body.title,
        body=body.body,
    )
    if not row:
        raise HTTPException(404, "Шаблон не найден")
    return {"template": row}


@app.delete("/api/manager/requisites-templates/{template_id}")
async def delete_requisites_template(
    template_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    if not delete_template(store, user.telegram_id, template_id):
        raise HTTPException(404, "Шаблон не найден")
    return {"ok": True}


@app.get("/api/manager/global-message-templates")
async def get_global_message_templates(
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    from bot import global_macros

    if not is_manager(user.telegram_id):
        raise HTTPException(403, "Недостаточно прав")
    rows = global_macros.list_global_macros(store)
    return {
        "customer": [r for r in rows if r.get("role") == "customer"],
        "executor": [r for r in rows if r.get("role") == "executor"],
    }


@app.get("/api/manager/message-templates")
async def get_message_templates(
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    rows = list_message_templates(store, user.telegram_id)
    return {"templates": rows}


@app.get("/api/manager/executor-message-templates")
async def executor_message_templates(user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return {"templates": list_message_templates(store, f"{user.telegram_id}:executor")}


@app.post("/api/manager/executor-message-templates")
async def create_executor_message_template(body: MessageTemplateIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return {"template": upsert_message_template(store, f"{user.telegram_id}:executor", template_id=None, title=body.title, body=body.body)}


@app.put("/api/manager/executor-message-templates/order")
async def order_executor_message_templates(body: TemplateOrderIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return {"templates": reorder_message_templates(store, f"{user.telegram_id}:executor", body.ids)}


@app.put("/api/manager/executor-message-templates/{template_id}")
async def update_executor_message_template(template_id: str, body: MessageTemplateIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    row = upsert_message_template(store, f"{user.telegram_id}:executor", template_id=template_id, title=body.title, body=body.body)
    if not row:
        raise HTTPException(404, "Шаблон не найден")
    return {"template": row}


@app.delete("/api/manager/executor-message-templates/{template_id}")
async def delete_executor_message_template(template_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    if not delete_message_template(store, f"{user.telegram_id}:executor", template_id):
        raise HTTPException(404, "Шаблон не найден")
    return {"ok": True}


@app.post("/api/manager/message-templates")
async def post_message_template(
    body: MessageTemplateIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    row = upsert_message_template(
        store,
        user.telegram_id,
        template_id=None,
        title=body.title,
        body=body.body,
    )
    return {"template": row}


@app.put("/api/manager/message-templates/order")
async def put_message_templates_order(
    body: TemplateOrderIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    rows = reorder_message_templates(store, user.telegram_id, body.ids)
    return {"templates": rows}


@app.put("/api/manager/message-templates/{template_id}")
async def put_message_template(
    template_id: str,
    body: MessageTemplateIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    row = upsert_message_template(
        store,
        user.telegram_id,
        template_id=template_id,
        title=body.title,
        body=body.body,
    )
    if not row:
        raise HTTPException(404, "Шаблон не найден")
    return {"template": row}


@app.delete("/api/manager/message-templates/{template_id}")
async def delete_message_template_api(
    template_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    if not delete_message_template(store, user.telegram_id, template_id):
        raise HTTPException(404, "Шаблон не найден")
    return {"ok": True}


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
    order = _resolve_order(order_id)
    if not order: raise HTTPException(404, "Заказ не найден")
    allowed, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not allowed: raise HTTPException(403, tip)
    updated, error = store.reassign_executor(order.id, user.telegram_id)
    if not updated: raise HTTPException(409, error or "Переназначение недоступно")
    from bot.executor_offers import notify_pending_offers
    from bot.executor_difficulty import notify_difficulties
    try:
        async def notify(bot: Bot):
            await notify_difficulties(bot)
            await notify_pending_offers(bot, [o for o in store.executor_offers if o.get("order_id") == order.id and o.get("status") == "pending" and not o.get("notified_at")])
        await _with_bot(notify)
    except Exception:
        pass
    return {"ok": True}


@app.post("/api/manager/orders/{order_id}/resume-executor")
async def resume_order_executor(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _resolve_order(order_id)
    if not order: raise HTTPException(404, "Заказ не найден")
    allowed, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not allowed: raise HTTPException(403, tip)
    updated, error = store.resume_executor(order.id, user.telegram_id)
    if not updated: raise HTTPException(409, error or "Действие недоступно")
    try:
        from bot.executor_difficulty import notify_difficulties
        await _with_bot(notify_difficulties)
    except Exception:
        pass
    return {"ok": True}


class DisputeResolveIn(BaseModel):
    decision: str = Field(min_length=5, max_length=2000)


@app.post("/api/manager/orders/{order_id}/disputes/{dispute_id}/resolve")
async def resolve_customer_dispute(order_id: str, dispute_id: str, body: DisputeResolveIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _resolve_order(order_id)
    if not order: raise HTTPException(404, "Заказ не найден")
    allowed, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not allowed: raise HTTPException(403, tip)
    dispute = next((d for d in order.disputes if d.get("id") == dispute_id), None)
    if not dispute or dispute.get("status") != "open": raise HTTPException(409, "Спор уже закрыт или не найден")
    decision = body.decision.strip()
    if len(decision) < 5: raise HTTPException(400, "Опишите решение")
    from bot.customer_disputes import resolve_dispute, notify_dispute_resolutions
    resolve_dispute(order, dispute, user.telegram_id, decision)
    try:
        await _with_bot(notify_dispute_resolutions)
    except Exception:
        pass
    return {"ok": True}


@app.post("/api/manager/orders/{order_id}/executor-acceptance/seen")
async def acknowledge_executor_acceptance(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    allowed, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not allowed:
        raise HTTPException(403, tip)
    order.executor_acceptance_seen = True
    store.save()
    return {"ok": True}


class OrderAdvanceIn(BaseModel):
    action: str = Field(min_length=1, max_length=40)


@app.post("/api/manager/orders/{order_id}/claim")
async def post_order_claim(
    order_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")

    async def run(bot: Bot) -> dict:
        ok, err = await action_claim_order(bot, order, manager_id=user.telegram_id)
        if not ok:
            if err == "ORDER_AUTO_ASSIGNED":
                who = store.order_claimed_by(order.id)
                raise HTTPException(
                    400,
                    f"Заказ закреплён за менеджером tg:{who}. "
                    f"Общего пула заказов нет.",
                )
            raise HTTPException(400, "Заказы не берутся из общего пула")
        fresh = store.orders.get(order.id)
        return {
            "claimed": True,
            "application": _order_item(fresh or order, manager_telegram_id=user.telegram_id),
        }

    return await _with_bot(run)


@app.post("/api/manager/orders/{order_id}/advance")
async def post_order_advance(
    order_id: str,
    body: OrderAdvanceIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    ok_act, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)
    if order.executor_telegram_id and body.action.strip() == "submit_review":
        raise HTTPException(409, "Исполнитель должен передать работу через бота")
    if store.submissions_for_order(order.id) and body.action.strip() == "accept_quality":
        raise HTTPException(409, "Используйте проверку переданной работы")

    async def run(bot: Bot) -> dict:
        ok, err = await action_advance_order(
            bot, order, manager_id=user.telegram_id, action=body.action.strip()
        )
        if not ok:
            raise _terminal_http_error(err)
        fresh = store.orders.get(order.id)
        return {
            "advanced": True,
            "application": _order_item(fresh or order, manager_telegram_id=user.telegram_id),
        }

    return await _with_bot(run)


@app.post("/api/manager/orders/{order_id}/complete")
async def post_order_complete(
    order_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    ok_act, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)

    async def run(bot: Bot) -> dict:
        ok, err = await action_complete_order(bot, order, manager_id=user.telegram_id)
        if not ok:
            raise _terminal_http_error(err)
        return {"status": "closed", "order_id": order.id}

    return await _with_bot(run)


@app.post("/api/manager/orders/{order_id}/refuse")
async def post_order_refuse(
    order_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    ok_act, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)

    async def run(bot: Bot) -> dict:
        ok, err = await action_refuse_order(bot, order, manager_id=user.telegram_id)
        if not ok:
            raise _terminal_http_error(err)
        return {"status": "cancelled", "order_id": order.id}

    return await _with_bot(run)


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
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    ok, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not ok:
        raise HTTPException(403, tip)
    if not order.executor_telegram_id:
        raise HTTPException(409, "Чат доступен после принятия заказа исполнителем")
    if sending and order.status in store._TERMINAL_ORDER_STATUSES:
        raise HTTPException(409, "Заказ закрыт")
    return order


class OrderDeadlineIn(BaseModel):
    deadline_at: str | None = None


class WorkReviewIn(BaseModel):
    decision: str
    comment: str = Field(default="", max_length=4000)


@app.put("/api/manager/orders/{order_id}/deadline")
async def set_order_deadline(order_id: str, body: OrderDeadlineIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _resolve_order(order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден")
    ok, tip = store.manager_may_act_on_order(order.id, user.telegram_id)
    if not ok:
        raise HTTPException(403, tip)
    if order.status in store._TERMINAL_ORDER_STATUSES:
        raise HTTPException(409, "Заказ закрыт")
    value = None
    if body.deadline_at:
        try:
            parsed = datetime.fromisoformat(body.deadline_at.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("timezone required")
            value = parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            raise HTTPException(400, "Укажите дату и время с часовым поясом")
    order.deadline_at = value
    order.reminder_flags.pop("deadline_soon", None)
    order.reminder_flags.pop("deadline_overdue", None)
    store.save()
    notified = False
    if order.executor_telegram_id:
        from zoneinfo import ZoneInfo
        label = datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M МСК") if value else "не установлен"
        try:
            async def notify(bot: Bot):
                await bot.send_message(order.executor_telegram_id, f"📅 Срок заказа <code>{order.id[:8]}</code>: {label}.")
            await _with_bot(notify)
            notified = True
        except Exception:
            pass
    return {"deadline_at": value, "executor_notified": notified}


@app.get("/api/manager/orders/{order_id}/work-submissions")
async def list_work_submissions(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _executor_chat_order(order_id, user)
    return {"submissions": store.submissions_for_order(order.id), "status": order.status}


@app.post("/api/manager/orders/{order_id}/work-submissions/review")
async def review_work_submission(order_id: str, body: WorkReviewIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _executor_chat_order(order_id, user, sending=True)
    row, err = store.review_executor_work(order.id, user.telegram_id, body.decision, body.comment)
    if not row:
        raise HTTPException(409, err or "Не удалось сохранить решение")
    from bot.executor_notify import retry_work_notifications
    try:
        async def notify(bot: Bot):
            await retry_work_notifications(bot)
        await _with_bot(notify)
    except Exception:
        pass
    return {"submission": row, "executor_notified": not row.get("executor_review_notice_pending", False)}


from bot.app_locks import application_lock as _application_lock


class WorkDeliveryIn(BaseModel):
    submission_id: str = Field(min_length=1, max_length=80)
    indices: list[int] = Field(min_length=1, max_length=10)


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
        validate_legacy_delivery_indices(row, pending or indices)
        if not pending:
            return {"sent": [], "failed": [], "already_sent": indices}
        ids = catalog_ids_for_submission_indices(store, app, row, pending)
        await dispatch_delivery_manifest(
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
    from uuid import uuid4
    order, payout = _payout_for_manager(order_id, user)
    if order.status != "payout_pending" or payout.get("status") != "requisites_confirmed" or payout.get("amount_kopecks") is None:
        raise HTTPException(409, "Нужны подтверждённые реквизиты и сумма")
    version = payout.get("requisites_version")
    raw = await file.read()
    if not raw or len(raw) > _MAX_MANAGER_UPLOAD:
        raise HTTPException(400, "Нужен файл размером до 20 МБ")
    filename = (file.filename or "receipt").strip()[:200]
    async def upload(bot: Bot):
        sent = await bot.send_document(user.telegram_id, BufferedInputFile(raw, filename=filename), caption=f"Черновик чека по заказу {order.id[:8]}")
        return sent.document.file_id
    try:
        file_id = await _with_bot(upload)
    except Exception:
        raise HTTPException(502, "Не удалось сохранить файл в Telegram")
    if order.status != "payout_pending" or payout.get("status") != "requisites_confirmed" or payout.get("requisites_version") != version:
        raise HTTPException(409, "Реквизиты изменились; проверьте их и приложите чек заново")
    draft_version = uuid4().hex[:8]
    payout["receipt_draft"] = {"receipt": {"kind": "document", "file_id": file_id, "name": filename}, "version": draft_version, "requisites_version": version, "manager_id": user.telegram_id}
    store.save()
    return {"version": draft_version, "filename": filename}


class PayoutConfirmIn(BaseModel):
    version: str = Field(min_length=1, max_length=50)


@app.post("/api/manager/orders/{order_id}/payout/confirm")
async def confirm_executor_payout(order_id: str, body: PayoutConfirmIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order, payout = _payout_for_manager(order_id, user)
    draft = payout.get("receipt_draft") or {}
    if not draft or draft.get("version") != body.version or draft.get("requisites_version") != payout.get("requisites_version"):
        raise HTTPException(409, "Черновик устарел, проверьте реквизиты и чек")
    payout["receipt"] = draft["receipt"]
    updated, error = store.complete_executor_payout(order.id, user.telegram_id)
    if not updated:
        payout.pop("receipt", None)
        raise HTTPException(409, error or "Выплата недоступна")
    payout.pop("receipt_draft", None)
    store.save()
    try:
        from bot.executor_payout import send_receipt
        async def send(bot: Bot):
            await send_receipt(bot, order, payout)
        await _with_bot(send)
    except Exception:
        pass
    return {"ok": True, "receipt_pending": bool(payout.get("receipt_pending"))}


@app.post("/api/manager/orders/{order_id}/payout/discard")
async def discard_payout_receipt(order_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order, payout = _payout_for_manager(order_id, user)
    if order.status != "payout_pending":
        raise HTTPException(409, "Выплата завершена")
    payout.pop("receipt_draft", None)
    store.save()
    return {"ok": True}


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
    order = _executor_chat_order(order_id, user)
    rows = store.executor_conversation(order.id)
    changed = False
    for row in rows:
        if row.get("sender") == "executor" and not row.get("manager_read"):
            row["manager_read"] = True
            changed = True
    if changed:
        store.save()
    return {"messages": rows, "closed": order.status in store._TERMINAL_ORDER_STATUSES}


@app.post("/api/manager/orders/{order_id}/executor-chat")
async def executor_chat_send(order_id: str, body: SendMessageIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    order = _executor_chat_order(order_id, user, sending=True)
    message = body.text.strip()
    if not message or len(message) > 4000:
        raise HTTPException(400, "Введите сообщение длиной до 4000 символов")
    reply_id = body.reply_to_msg_id if any(r.get("id") == body.reply_to_msg_id for r in store.executor_conversation(order.id)) else None
    row = store.add_executor_message(order.id, "manager", user.telegram_id, message, reply_to_msg_id=reply_id)
    from bot.executor_notify import notify_executor_messages
    try:
        async def notify(bot: Bot):
            await notify_executor_messages(bot, order.executor_telegram_id)
        await _with_bot(notify)
    except Exception:
        pass
    return {"delivered": True, "notified": bool(row.get("executor_notified"))}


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
    if not settings.bot_token:
        raise HTTPException(500, "BOT_TOKEN не задан")
    bot = make_bot(settings.bot_token)
    try:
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
    finally:
        await bot.session.close()
    return {"delivered": ok, "application_id": app.id}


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
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)
    if app.status != "awaiting_price":
        raise HTTPException(400, "Цена уже согласована для этой заявки")
    req = body.payment_requisites.strip()
    stages = [stage.model_dump() for stage in body.payment_stages] if body.payment_stages is not None else None
    if stages is not None and (len(stages) != 3 or sum(stage["amount_rub"] for stage in stages) != body.price_rub or any(not stage["description"].strip() for stage in stages)):
        raise HTTPException(422, "Укажите три части с суммами, равными общей стоимости")
    updated = store.set_quoted(
        app.id, body.price_rub, payment_requisites=req, payment_stages=stages
    )
    if not updated:
        raise HTTPException(400, "Не удалось сохранить цену")
    parts_note = ""
    if updated.payment_stages:
        parts_note = "\n" + "\n".join(f"Часть {i + 1}: {s['description']} — {s['amount_rub']} ₽" for i, s in enumerate(updated.payment_stages)) + "\nСейчас оплачивается часть 1."
    elif updated.parts_count:
        parts_note = f" (~{body.price_rub // updated.parts_count} ₽/часть)"
    thread_line = (
        f"Согласована цена: {body.price_rub} ₽{parts_note}.\n"
        f"Реквизиты:\n{req}\n"
        "Оплата — экран «Оплатить» или чек в боте."
    )
    store.log_manager_out(
        updated.id,
        thread_line.strip(),
        customer_telegram_id=updated.customer_telegram_id,
        manager_telegram_id=user.telegram_id,
        kind="quote",
    )
    store.push_customer_message(
        updated.customer_telegram_id,
        thread_line.strip(),
        kind="quote",
        application_id=updated.id,
    )
    async def notify_customer(bot: Bot) -> dict:
        from bot.customer_notify import notify_customer_manager_reply

        await notify_customer_manager_reply(
            bot,
            updated,
            kind="quote",
            hint=(f"Платёж 1 из 3: {updated.amount_due()} ₽ · всего {body.price_rub} ₽" if updated.payment_stages else f"{body.price_rub} ₽"),
            manager_id=user.telegram_id,
        )
        return {
            "application_id": updated.id,
            "status": updated.status,
            "price_rub": body.price_rub,
            "payment_requisites": req,
        }

    if settings.bot_token:
        return await _with_bot(notify_customer)
    return {
        "application_id": updated.id,
        "status": updated.status,
        "price_rub": body.price_rub,
        "payment_requisites": req,
    }


@app.post("/api/manager/applications/{app_id}/payment-form")
async def post_payment_form(
    app_id: str,
    body: QuoteIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    """Обновить сумму и реквизиты, пока клиент ещё не отправил чек на проверку."""
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)
    if app.status != "awaiting_payment":
        raise HTTPException(400, "Форма оплаты только для статуса «ожидает оплаты»")
    if store.has_open_payment_verify(app.id):
        raise HTTPException(409, "Чек уже на проверке — дождитесь решения")
    req = body.payment_requisites.strip()
    updated = store.update_payment_form(
        app.id, body.price_rub, payment_requisites=req
    )
    if not updated:
        raise HTTPException(400, "Не удалось сохранить форму оплаты")
    parts_note = ""
    if updated.parts_count:
        parts_note = f" (~{body.price_rub // updated.parts_count} ₽/часть)"
    thread_line = (
        f"Форма оплаты: {body.price_rub} ₽{parts_note}.\n"
        f"Реквизиты:\n{req}\n"
        "Оплата — экран «Оплатить» в боте."
    )
    store.log_manager_out(
        updated.id,
        thread_line.strip(),
        customer_telegram_id=updated.customer_telegram_id,
        manager_telegram_id=user.telegram_id,
        kind="quote",
    )
    store.push_customer_message(
        updated.customer_telegram_id,
        thread_line.strip(),
        kind="quote",
        application_id=updated.id,
    )

    async def notify_customer(bot: Bot) -> dict:
        from bot.customer_notify import notify_customer_manager_reply

        await notify_customer_manager_reply(
            bot,
            updated,
            kind="quote",
            hint=f"{body.price_rub} ₽ · реквизиты",
            manager_id=user.telegram_id,
        )
        item = _app_item(updated, manager_telegram_id=user.telegram_id)
        return {
            "application_id": updated.id,
            "status": updated.status,
            "price_rub": body.price_rub,
            "payment_requisites": req,
            "application": item,
        }

    if settings.bot_token:
        return await _with_bot(notify_customer)
    item = _app_item(updated, manager_telegram_id=user.telegram_id)
    return {
        "application_id": updated.id,
        "status": updated.status,
        "price_rub": body.price_rub,
        "payment_requisites": req,
        "application": item,
    }


async def _with_bot(coro):
    if not settings.bot_token:
        raise HTTPException(500, "BOT_TOKEN не задан")
    bot = make_bot(settings.bot_token)
    try:
        return await coro(bot)
    finally:
        await bot.session.close()


@app.post("/api/manager/applications/{app_id}/claim")
async def post_claim(
    app_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")

    async def run(bot: Bot) -> dict:
        ok, err = await action_claim(bot, app, manager_id=user.telegram_id)
        if not ok:
            if err == "TASK_ALREADY_CLAIMED":
                who = store.application_claimed_by(app.id)
                raise HTTPException(
                    409,
                    f"Заявку взял менеджер tg:{who}" if who else _CLAIM_ERR.get(err, "Не удалось взять"),
                )
            raise HTTPException(400, _CLAIM_ERR.get(err or "", "Не удалось взять"))
        fresh = store.applications.get(app.id)
        return {
            "claimed": True,
            "application": _app_item(fresh or app, manager_telegram_id=user.telegram_id),
        }

    return await _with_bot(run)


def _terminal_http_error(err: str | None) -> HTTPException:
    msg = err or "Не удалось изменить статус"
    code = 409 if "уже завершена" in msg.lower() else 400
    return HTTPException(code, msg)


@app.post("/api/manager/applications/{app_id}/complete")
async def post_complete(
    app_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)

    async def run(bot: Bot) -> dict:
        ok, err = await action_complete(bot, app, manager_id=user.telegram_id)
        if not ok:
            raise _terminal_http_error(err)
        return {"status": "closed", "application_id": app.id}

    return await _with_bot(run)


@app.post("/api/manager/applications/{app_id}/refuse")
async def post_refuse(
    app_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)

    async def run(bot: Bot) -> dict:
        ok, err = await action_refuse(bot, app, manager_id=user.telegram_id)
        if not ok:
            raise _terminal_http_error(err)
        return {"status": "cancelled", "application_id": app.id}

    return await _with_bot(run)


@app.post("/api/manager/applications/{app_id}/payment/confirm")
async def post_payment_confirm(
    app_id: str,
    body: ConfirmPaymentIn = ConfirmPaymentIn(),
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)
    from bot.manager_finance_service import verify_manager_payment

    async with _application_lock(app.id):
        app = _resolve_app(app_id)
        if not app:
            raise HTTPException(404, "Заявка не найдена")
        payload = {
            "receiptVersion": body.receipt_version or app.payment_receipt_version,
            "actualAmount": body.actual_amount,
            "bankConfirmed": body.bank_confirmed,
            "managerComment": body.manager_comment,
        }
        await verify_manager_payment(store, app, user, payload)
        updated = store.applications.get(app.id)
        order = store.order_for_application(updated.id)
        return {
            "application": _app_item(updated, manager_telegram_id=user.telegram_id),
            "order_id": order.id if order else None,
            "status": updated.status,
        }


@app.post("/api/manager/applications/{app_id}/payment/reject")
async def post_payment_reject(
    app_id: str,
    body: RejectPaymentIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    ok_act, tip = store.manager_may_act_on_application(app.id, user.telegram_id)
    if not ok_act:
        raise HTTPException(403, tip)
    from bot.manager_finance_service import reject_manager_payment

    class _Actor:
        def __init__(self, telegram_id: int):
            self.telegram_id = telegram_id

    async with _application_lock(app.id):
        app = _resolve_app(app_id)
        if not app:
            raise HTTPException(404, "Заявка не найдена")
        await reject_manager_payment(
            store,
            app,
            _Actor(user.telegram_id),
            {
                "receiptVersion": body.receipt_version or app.payment_receipt_version,
                "reason": body.note.strip(),
            },
        )
        updated = store.applications.get(app.id)
        return {"application": _app_item(updated, manager_telegram_id=user.telegram_id)}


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
    download_user = _user_for_file_download(request, app.id, file_id)
    from bot.manager_panel import accessible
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
        display = attachment_display_filename(app.id, file_id, "", mime)
        force_dl = request.query_params.get("download") == "1"
        inline = not force_dl and (
            mime.startswith("image/")
            or mime.startswith("video/")
            or mime == "application/pdf"
        )
        return Response(
            content=data,
            media_type=mime,
            headers={
                "Content-Disposition": _content_disposition_filename(display, inline=inline),
                "Cache-Control": "private, max-age=1800",
                "Content-Length": str(len(data)),
            },
        )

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
        display = attachment_display_filename(app.id, file_id, filename, mime)
        force_dl = request.query_params.get("download") == "1"
        inline = not force_dl and (
            mime.startswith("image/")
            or mime.startswith("video/")
            or mime == "application/pdf"
        )
        return Response(
            content=data,
            media_type=mime,
            headers={
                "Content-Disposition": _content_disposition_filename(
                    display, inline=inline
                ),
                "Cache-Control": "private, max-age=1800",
                "Content-Length": str(len(data)),
            },
        )

    return await _with_bot(load)




@app.get("/api/customer/orders/{order_id}/deliveries")
async def get_customer_order_deliveries(
    order_id: str,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    from bot.manager_delivery_service import customer_delivery_slots

    order = _resolve_order(order_id)
    if not order or order.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заказ не найден")
    deliveries = []
    for submission in store.submissions_for_order(order.id):
        manifest = submission.get("delivery") or {}
        if not manifest.get("completed") and not manifest.get("files"):
            continue
        deliveries.append(
            {
                "submissionId": submission["id"],
                "version": submission.get("version"),
                "stage": submission.get("stage", 0),
                "completedAt": manifest.get("time"),
                "note": manifest.get("note", ""),
                "files": [
                    {"slot": row.get("slot"), "name": row.get("name"), "catalogId": row.get("catalog_id")}
                    for row in customer_delivery_slots(submission)
                ],
            }
        )
    return {"orderId": order.id, "deliveries": deliveries}


@app.get("/api/customer/applications/{app_id}/payment")
async def get_customer_payment_view(
    app_id: str,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    return customer_payment_payload(app)


@app.post("/api/customer/applications/{app_id}/quote/accept")
async def post_customer_accept_quote(
    app_id: str,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    updated, error = store.accept_quote(app.id, user.telegram_id)
    if not updated:
        raise HTTPException(409, error or "Цена недоступна")
    return {"application": customer_payment_payload(updated)}


@app.post("/api/customer/applications/{app_id}/materials/submit")
async def post_customer_submit_materials(
    app_id: str,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    updated, error = store.submit_materials(app.id, user.telegram_id)
    if not updated:
        raise HTTPException(409, error or "Материалы сейчас не ожидаются")
    return {"application_id": updated.id, "status": updated.status}


@app.post("/api/customer/applications/{app_id}/payment/extend-request")
async def post_customer_payment_extend_request(
    app_id: str,
    body: CustomerCommentIn,
    user: WebAppUser = Depends(get_customer_webapp_user),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    if app.status != "awaiting_payment":
        raise HTTPException(409, "Оплата сейчас не ожидается")
    store._create_work_task(
        "payment_extend",
        "application",
        app.id,
        priority=6,
        preview=f"Заказчик просит продлить срок оплаты: {body.comment[:300]}",
    )
    app.reminder_flags["payment_extend_requested"] = utc_now_iso()
    store.save()
    return {"ok": True, "application_id": app.id}


@app.post("/api/customer/applications/{app_id}/report-paid")
async def post_customer_report_paid(
    app_id: str,
    file: UploadFile | None = File(None),
    files: list[UploadFile] = File(default=[]),
    user: WebAppUser = Depends(get_customer_webapp_user),
    payment_stage: int | None = Form(None),
) -> dict:
    app = _resolve_app(app_id)
    if not app or app.customer_telegram_id != user.telegram_id:
        raise HTTPException(404, "Заявка не найдена")
    if app.status != "awaiting_payment":
        raise HTTPException(400, "Сейчас оплата не ожидается")
    if store.has_open_payment_verify(app.id):
        raise HTTPException(409, "Оплата уже на проверке")
    if app.payment_stages and payment_stage != app.current_stage:
        raise HTTPException(409, "Часть работы изменилась. Откройте актуальную карточку оплаты")
    receipt_version = app.payment_receipt_version
    uploads: list[UploadFile] = []
    if file is not None:
        uploads.append(file)
    uploads.extend(files or [])
    if not uploads:
        raise HTTPException(400, "Прикрепите хотя бы один файл")
    if len(uploads) > 3:
        raise HTTPException(400, "Не больше 3 файлов за раз")

    async def run(bot: Bot) -> dict:
        records: list[dict] = []
        for up in uploads:
            raw = await up.read()
            if not raw:
                raise HTTPException(400, "Пустой файл")
            if len(raw) > _MAX_MANAGER_UPLOAD:
                raise HTTPException(413, f"Файл больше {settings.customer_max_file_mb} МБ")
            if attachment_too_large(len(raw)):
                raise HTTPException(413, f"Файл больше {settings.customer_max_file_mb} МБ")
            filename = (up.filename or "receipt").strip()[:200] or "receipt"
            mime = resolve_content_mime(
                raw,
                (up.content_type or "").split(";", 1)[0].strip(),
                filename,
            )
            from bot.file_service_client import ufs_enabled
            from bot.ufs_file_ref import ufs_file_id
            from bot.ufs_upload import mirror_to_ufs_or_fail

            if ufs_enabled():
                digest = hashlib.sha256(raw).hexdigest()
                version_id = await mirror_to_ufs_or_fail(
                    scope_id=app.id,
                    actor_id=user.telegram_id,
                    name=filename,
                    raw=raw,
                    idempotency_key=f"customer-payment:{app.id}:{digest}",
                    source="customer_payment",
                )
                records.append(
                    make_receipt_record(
                        file_id=ufs_file_id(version_id),
                        kind="document",
                        name=filename,
                        size=len(raw),
                        ufs_version_id=version_id,
                    )
                )
                continue
            as_photo = mime.startswith("image/") and not filename.lower().endswith(".pdf")
            file_id, kind = await store_receipt_in_telegram(
                bot, user.telegram_id, raw, filename, as_photo=as_photo
            )
            records.append(
                make_receipt_record(
                    file_id=file_id,
                    kind=kind,
                    name=filename,
                    size=len(raw),
                )
            )
        receipt = make_receipt_bundle(records)
        if app.payment_stages and (
            payment_stage != app.current_stage
            or receipt_version != app.payment_receipt_version
        ):
            raise HTTPException(409, "Платёж изменился. Откройте актуальную карточку оплаты")
        updated = store.report_payment(app.id, receipt=receipt)
        if not updated:
            raise HTTPException(409, "Оплата уже на проверке")
        await finalize_payment_report(
            bot, updated, receipt, customer_telegram_id=user.telegram_id
        )
        fresh = store.applications.get(app.id) or updated
        return customer_payment_payload(fresh)

    return await _with_bot(run)


@app.get("/customer/payment", response_class=HTMLResponse)
async def customer_payment_index() -> HTMLResponse:
    index = CUSTOMER_PAYMENT_DIR / "index.html"
    if not index.exists():
        raise HTTPException(404, "customer payment webapp not built")
    html = index.read_text(encoding="utf-8")
    try:
        build = int((CUSTOMER_PAYMENT_DIR / "app.js").stat().st_mtime)
    except OSError:
        build = 0
    html = html.replace("?v=__BUILD__", f"?v={build}")
    if settings.webapp_dev_bypass:
        for uid, role in store.roles.items():
            if role == "customer":
                html = html.replace(
                    "</head>",
                    f'  <meta name="dev-customer-id" content="{uid}" />\n  </head>',
                    1,
                )
                break
    return HTMLResponse(
        html,
        headers={"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"},
    )


async def manager_chat_index() -> HTMLResponse:
    index = WEBAPP_DIR / "index.html"
    if not index.exists():
        raise HTTPException(404, "webapp not built")
    html = index.read_text(encoding="utf-8")
    try:
        build = int((WEBAPP_DIR / "app.js").stat().st_mtime)
    except OSError:
        build = 0
    html = html.replace("?v=__BUILD__", f"?v={build}")
    if settings.webapp_dev_bypass and settings.manager_ids():
        mid = next(iter(settings.manager_ids()))
        html = html.replace(
            "</head>",
            f'  <meta name="dev-manager-id" content="{mid}" />\n  </head>',
            1,
        )
    return HTMLResponse(
        html,
        headers={"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"},
    )


@app.get("/manager/chat")
async def embedded_manager_chat() -> HTMLResponse:
    return await manager_chat_index()


_MANAGER_V2_CSS_TAG_RE = re.compile(
    r'<link\s+rel="stylesheet"\s+href="/manager-static/([^"?]+)\?v=__BUILD__"\s*/?>'
)
_MANAGER_V2_JS_TAG_RE = re.compile(
    r'<script\s+src="/manager-static/([^"?]+)\?v=__BUILD__"\s*>\s*</script>'
)


def _manager_v2_bundle_names(kind: str) -> tuple[str, ...]:
    """Return the panel-v2 assets in the exact order used by index.html."""
    directory = WEBAPP_DIR.parent / "manager_v2"
    html = (directory / "index.html").read_text(encoding="utf-8")
    pattern = _MANAGER_V2_CSS_TAG_RE if kind == "css" else _MANAGER_V2_JS_TAG_RE
    return tuple(pattern.findall(html))


def _manager_v2_bundle(kind: str) -> tuple[bytes, str]:
    """Concatenate panel scripts/styles so a slow tunnel needs few requests.

    The Mini App is often opened through a free SSH tunnel.  Eighteen separate
    asset requests make the first render fragile: one stalled request leaves the
    panel blank.  Concatenating preserves the original execution order and lets
    GZipMiddleware compress a single response.
    """
    directory = WEBAPP_DIR.parent / "manager_v2"
    chunks: list[str] = []
    for name in _manager_v2_bundle_names(kind):
        path = (directory / name).resolve()
        if path.parent != directory.resolve() or not path.is_file():
            continue
        body = path.read_text(encoding="utf-8")
        # A top-level semicolon is harmless in JS but starts an invalid CSS
        # selector and swallows the first rule of the next file.
        suffix = "\n;\n" if kind == "js" else "\n"
        chunks.append(f"\n/* {name} */\n{body}{suffix}")
    media_type = "text/css; charset=utf-8" if kind == "css" else "text/javascript; charset=utf-8"
    return "".join(chunks).encode("utf-8"), media_type


@app.get("/manager-static/__bundle.css", include_in_schema=False)
@app.get("/manager-static/__bundle.js", include_in_schema=False)
async def manager_v2_bundle(request: Request) -> Response:
    kind = "css" if request.url.path.endswith(".css") else "js"
    body, media_type = _manager_v2_bundle(kind)
    return Response(
        content=body,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/")
@app.get("/manager-v2")
async def manager_index() -> HTMLResponse:
    directory = WEBAPP_DIR.parent / "manager_v2"
    html = (directory / "index.html").read_text(encoding="utf-8")
    build = max(int(path.stat().st_mtime) for path in directory.iterdir() if path.is_file())
    css_names = _manager_v2_bundle_names("css")
    js_names = _manager_v2_bundle_names("js")
    if css_names:
        html = _MANAGER_V2_CSS_TAG_RE.sub("", html)
        html = html.replace(
            "</head>",
            '<link rel="stylesheet" href="/manager-static/__bundle.css?v=__BUILD__"></head>',
            1,
        )
    if js_names:
        html = _MANAGER_V2_JS_TAG_RE.sub("", html)
        html = html.replace(
            "</head>",
            '<link rel="preload" as="script" href="/manager-static/__bundle.js?v=__BUILD__"></head>',
            1,
        )
        html = html.replace(
            "</body>",
            '<script src="/manager-static/__bundle.js?v=__BUILD__"></script></body>',
            1,
        )
    html = html.replace("__BUILD__", str(build))
    if settings.webapp_dev_bypass and not settings.webapp_production and settings.manager_ids():
        mid = min(settings.manager_ids())
        html = html.replace("</head>", f'<meta name="dev-manager-id" content="{mid}"></head>')
    shifts = "1" if settings.manager_shifts_enabled else "0"
    html = html.replace("</head>", f'<meta name="manager-shifts-enabled" content="{shifts}"></head>', 1)
    prod = "1" if settings.webapp_production else "0"
    html = html.replace("</head>", f'<meta name="webapp-production" content="{prod}"></head>', 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


from bot.admin_panel_api import router as admin_panel_router
from bot.owner_access_api import router as owner_access_router
from bot.superuser_api import public_router as owner_public_router
from bot.superuser_api import router as owner_router
from bot.manager_shifts_api import router as manager_shifts_router
from bot.manager_handoffs_api import router as manager_handoffs_router
from bot.manager_panel_api import router as manager_panel_router
from bot.ufs_admin_api import router as ufs_admin_router

app.include_router(admin_panel_router)
app.include_router(owner_access_router)
app.include_router(owner_router)
app.include_router(owner_public_router)
if settings.manager_shifts_enabled:
    app.include_router(manager_shifts_router)
app.include_router(manager_handoffs_router)
app.include_router(manager_panel_router)
app.include_router(ufs_admin_router)
from bot.manager_material_links import router as material_links_router
app.include_router(material_links_router)
app.mount("/manager-static", StaticFiles(directory=WEBAPP_DIR.parent / "manager_v2"), name="manager_panel_static")
ADMIN_DIR = WEBAPP_DIR.parent / "admin_v1"
if ADMIN_DIR.is_dir():
    app.mount("/admin-static", StaticFiles(directory=ADMIN_DIR), name="admin_panel_static")
OWNER_DIR = WEBAPP_DIR.parent / "superuser_v1"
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


@app.get("/admin")
async def admin_panel_index() -> HTMLResponse:
    directory = WEBAPP_DIR.parent / "admin_v1"
    html = (directory / "index.html").read_text(encoding="utf-8")
    build = max(int(path.stat().st_mtime) for path in directory.iterdir() if path.is_file())
    html = html.replace("__BUILD__", str(build))
    if settings.webapp_dev_bypass and not settings.webapp_production:
        from bot.manager_workspace_api import admin_ids

        aids = sorted(admin_ids())
        if aids:
            html = html.replace(
                "</head>",
                f'<meta name="dev-admin-id" content="{aids[0]}"></head>',
                1,
            )
    shifts = "1" if settings.manager_shifts_enabled else "0"
    html = html.replace("</head>", f'<meta name="manager-shifts-enabled" content="{shifts}"></head>', 1)
    prod = "1" if settings.webapp_production else "0"
    html = html.replace("</head>", f'<meta name="webapp-production" content="{prod}"></head>', 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def _owner_index_html() -> str:
    directory = WEBAPP_DIR.parent / "superuser_v1"
    html = (directory / "index.html").read_text(encoding="utf-8")
    build = max(int(path.stat().st_mtime) for path in directory.iterdir() if path.is_file())
    html = html.replace("__BUILD__", str(build))
    if settings.webapp_dev_bypass and not settings.webapp_production:
        from bot.staff_registry import staff_ids_for_role

        owner_ids = sorted(staff_ids_for_role("superuser"))
        if not owner_ids and settings.superuser_telegram_id.strip().isdigit():
            owner_ids = [int(settings.superuser_telegram_id.strip())]
        if owner_ids:
            html = html.replace(
                "</head>", f'<meta name="dev-admin-id" content="{owner_ids[0]}"></head>', 1
            )
    shifts = "1" if settings.manager_shifts_enabled else "0"
    html = html.replace("</head>", f'<meta name="manager-shifts-enabled" content="{shifts}"></head>', 1)
    prod = "1" if settings.webapp_production else "0"
    return html.replace("</head>", f'<meta name="webapp-production" content="{prod}"></head>', 1)


@app.get("/owner")
async def owner_panel_index() -> HTMLResponse:
    return HTMLResponse(_owner_index_html(), headers={"Cache-Control": "no-store"})


@app.get("/superuser")
async def superuser_panel_index() -> HTMLResponse:
    return HTMLResponse(_owner_index_html(), headers={"Cache-Control": "no-store"})


@app.get("/manager/staff-inbox")
async def staff_inbox_index() -> HTMLResponse:
    directory = WEBAPP_DIR.parent / "manager_v2"
    html = (directory / "staff-inbox.html").read_text(encoding="utf-8")
    build = max(int(path.stat().st_mtime) for path in directory.iterdir() if path.is_file())
    html = html.replace("__BUILD__", str(build))
    shifts = "1" if settings.manager_shifts_enabled else "0"
    html = html.replace("</head>", f'<meta name="manager-shifts-enabled" content="{shifts}"></head>', 1)
    prod = "1" if settings.webapp_production else "0"
    html = html.replace("</head>", f'<meta name="webapp-production" content="{prod}"></head>')
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})

from bot.executor_payments_webapp import router as executor_payments_router, WEB_DIR as EXECUTOR_PAYMENTS_DIR
app.include_router(executor_payments_router)
app.mount("/executor-payments-static", StaticFiles(directory=EXECUTOR_PAYMENTS_DIR), name="executor_payments_static")
