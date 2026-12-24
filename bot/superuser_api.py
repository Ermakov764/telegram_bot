"""Superuser / owner Mini App API (V1.1)."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from bot import owner_analytics, owner_model, owner_reports, storage
from bot.config import settings
from bot.owner_access_api import owner_user
from bot.owner_events import is_internal_telegram_id, record_product_event
from bot.owner_model import new_id, now_iso, now_utc, public_error
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/superuser")
public_router = APIRouter()

SECTIONS = ("sales", "marketing", "product", "team", "categories", "repeat", "seasonality")
PLATFORMS = {"Telegram", "VK", "Яндекс", "Авито", "QR", "Рекомендации", "Другое"}
CAMPAIGN_STATES = {"draft", "active", "paused", "ended", "archived"}
STAT_METRICS = {"impressions", "platform_clicks", "spend"}


def _fail(status: int, code: str, message: str, **kwargs) -> None:
    raise HTTPException(status, detail=public_error(code, message, **kwargs))


def _st():
    return storage.store


def _audit(user: WebAppUser, action: str, entity_type: str, entity_id: str = "",
           reason: str = "", before: dict | None = None, after: dict | None = None,
           result: str = "success") -> None:
    owner_model.audit(
        _st(), actor_id=user.telegram_id, active_role="superuser", action=action,
        entity_type=entity_type, entity_id=entity_id, reason=reason,
        before=before, after=after, result=result,
    )


def _save() -> None:
    _st().save()


def _period_params(date_from: str | None, date_to: str | None, timezone_name: str | None):
    return owner_model.period(date_from, date_to, timezone_name)


def _manager_or_404(manager_id: int) -> None:
    if manager_id <= 0 or manager_id >= 2**63:
        _fail(422, "INVALID_MANAGER", "Некорректный менеджер")
    known = set(owner_model.manager_ids(_st()))
    known |= {int(row.get("manager_id") or 0) for row in getattr(_st(), "owner_accruals", []) or []}
    if known and manager_id not in known:
        _fail(422, "UNKNOWN_MANAGER", "Менеджер не найден среди действующих или бывших сотрудников")


class CampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    platform: str = Field(default="Другое", max_length=40)
    channel: str = Field(default="", max_length=120)
    starts_on: str = ""
    ends_on: str = ""
    budget_rub: float | None = Field(default=None, ge=0, le=1_000_000_000)
    description: str = Field(default="", max_length=1000)
    state: str = "draft"


class CampaignPatch(BaseModel):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    platform: str | None = Field(default=None, max_length=40)
    channel: str | None = Field(default=None, max_length=120)
    starts_on: str | None = None
    ends_on: str | None = None
    budget_rub: float | None = Field(default=None, ge=0, le=1_000_000_000)
    description: str | None = Field(default=None, max_length=1000)
    state: str | None = None


class LinkIn(BaseModel):
    label: str = Field(default="", max_length=120)
    mode: Literal["redirect", "direct"] = "redirect"
    valid_until: str | None = None


class StatRowIn(BaseModel):
    date: str
    metric: Literal["impressions", "platform_clicks", "spend"]
    value: float = Field(ge=0, le=1_000_000_000)
    external_key: str = Field(default="", max_length=160)
    link_id: str = Field(default="", max_length=80)


class ImportIn(BaseModel):
    rows: list[StatRowIn] = Field(min_length=1, max_length=500)
    apply: bool = False
    source: str = Field(default="manual", max_length=40)


class AccrualIn(BaseModel):
    manager_id: int = Field(ge=1, lt=2**63)
    amount_rub: float = Field(gt=0, le=1_000_000_000)
    period_start: str
    period_end: str
    reason: str = Field(min_length=1, max_length=500)
    due_at: str | None = None
    order_id: str = Field(default="", max_length=80)
    stage: int | None = Field(default=None, ge=0, le=99)
    basis_key: str = Field(default="", max_length=160)


class AccrualCorrectIn(BaseModel):
    amount_rub: float = Field(gt=0, le=1_000_000_000)
    reason: str = Field(min_length=1, max_length=500)


class AllocationIn(BaseModel):
    accrual_id: str
    amount_rub: float = Field(gt=0, le=1_000_000_000)


class ManagerPayoutIn(BaseModel):
    manager_id: int = Field(ge=1, lt=2**63)
    allocations: list[AllocationIn] = Field(min_length=1, max_length=100)
    actual_at: str
    external_ref: str = Field(default="", max_length=160)
    evidence: str = Field(default="", max_length=500)


class ExpenseIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    category: str = Field(default="Прочее", max_length=80)
    amount_rub: float = Field(gt=0, le=1_000_000_000)
    actual_at: str
    state: Literal["paid", "planned", "accrued"] = "paid"
    note: str = Field(default="", max_length=1000)


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    to: Literal["administrator", "manager"] = "administrator"
    manager_id: int | None = Field(default=None, ge=1, lt=2**63)
    row: str = Field(default="", max_length=80)


class ReportIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    date_from: str = ""
    date_to: str = ""
    timezone_name: str | None = None
    mode: Literal["calendar", "cohort", "snapshot"] = "calendar"
    as_of: str | None = None
    sections: list[str] = Field(default_factory=lambda: list(owner_reports.SECTION_TITLES))
    format: Literal["xlsx", "csv", "json", "pdf"] = "xlsx"
    save_template: bool = False


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    params: dict[str, Any] = Field(default_factory=dict)


class SettingPatch(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    value: Any
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=500)


class TelemetryEventIn(BaseModel):
    event_id: str | None = Field(default=None, max_length=100)
    event_name: str
    occurred_at: str | None = None
    session_id: str | None = None
    attempt_id: str | None = None
    request_key: str | None = None
    screen_id: str | None = None
    action_id: str | None = None
    ui_version: str | None = None
    result: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class TelemetryBatchIn(BaseModel):
    events: list[TelemetryEventIn] = Field(min_length=1, max_length=50)


@router.get("/bootstrap")
async def bootstrap(user: WebAppUser = Depends(owner_user)):
    st = _st()
    staff_count = 0
    invitation_count = 0
    try:
        from bot.staff_access import list_invitations, list_staff

        staff_count = len(list_staff(actor_id=user.telegram_id))
        invitation_count = sum(
            1 for row in list_invitations(actor_id=user.telegram_id)
            if row.get("state") in {"created", "claimed"}
        )
    except Exception:
        pass
    settings_doc = owner_model.settings_document(st)
    reports = getattr(st, "owner_reports", []) or []
    data_points = [
        row.get("occurred_at") for row in getattr(st, "owner_events", []) or []
    ] + [getattr(app, "created_at", None) for app in st.applications.values()]
    data_from = min((value for value in data_points if value), default=None)
    unread_messages = sum(
        1 for row in getattr(st, "owner_messages", []) or []
        if row.get("sender") != "owner" and not row.get("read")
    )
    return {
        "owner": {"id": str(user.telegram_id), "name": f"Владелец {user.telegram_id}", "role": "superuser"},
        "botUsername": settings.bot_username.lstrip("@"),
        "capabilities": [
            "owner.analytics", "owner.finance", "owner.staff", "owner.campaigns",
            "owner.reports", "owner.audit", "owner.system", "owner.settings", "operations.read",
        ],
        "sections": list(SECTIONS),
        "reportSections": owner_reports.SECTION_TITLES,
        "platforms": sorted(PLATFORMS),
        "timezone": settings_doc["timezone"],
        "settingsVersion": int(settings_doc.get("_version") or 0),
        "counts": {
            "managers": len(owner_model.manager_ids(st)),
            "staff": staff_count,
            "invitations": invitation_count,
            "reportsRunning": sum(1 for row in reports if row.get("state") in {"queued", "running"}),
            "reportsFailed": sum(1 for row in reports if row.get("state") == "failed"),
            "unreadMessages": unread_messages,
        },
        "dataFrom": data_from,
        "asOf": now_iso(),
        "metricVersion": owner_model.METRIC_VERSION,
    }


@router.get("/overview")
async def overview(
    date_from: str = Query(default="", alias="from"),
    date_to: str = Query(default="", alias="to"),
    timezone_name: str = Query(default="", alias="timezone"),
    user: WebAppUser = Depends(owner_user),
):
    return owner_analytics.overview(
        _st(), date_from=date_from or None, date_to=date_to or None,
        timezone_name=timezone_name or None,
    )


@router.get("/analytics/{section}")
async def analytics(
    section: str,
    date_from: str = Query(default="", alias="from"),
    date_to: str = Query(default="", alias="to"),
    timezone_name: str = Query(default="", alias="timezone"),
    campaign_id: str = "",
    user: WebAppUser = Depends(owner_user),
):
    if section not in SECTIONS:
        _fail(404, "UNKNOWN_SECTION", "Раздел аналитики не найден")
    kwargs = {"date_from": date_from or None, "date_to": date_to or None,
              "timezone_name": timezone_name or None}
    if section == "marketing":
        return owner_analytics.marketing_analytics(_st(), campaign_id=campaign_id or None, **kwargs)
    fn = {
        "sales": owner_analytics.sales_analytics,
        "product": owner_analytics.product_analytics,
        "team": owner_analytics.team_analytics,
        "categories": owner_analytics.category_analytics,
        "repeat": owner_analytics.repeat_analytics,
        "seasonality": owner_analytics.seasonality_analytics,
    }[section]
    return fn(_st(), **kwargs)


@router.get("/analytics/drilldown/{token}")
async def drilldown(
    token: str,
    date_from: str = Query(default="", alias="from"),
    date_to: str = Query(default="", alias="to"),
    timezone_name: str = Query(default="", alias="timezone"),
    limit: int = Query(default=100, ge=1, le=500),
    user: WebAppUser = Depends(owner_user),
):
    start, end, tz = _period_params(date_from or None, date_to or None, timezone_name or None)
    kind = token.split(":", 1)[-1]
    rows = []
    for app in _st().applications.values():
        created = owner_model.parse_dt(app.created_at)
        if not created or not (start <= created < end):
            continue
        paid_at = app.first_paid_at or next(
            (stage.get("paid_at") for stage in app.payment_stages or [] if stage.get("paid_at")),
            None,
        )
        order = _st().order_for_application(app.id)
        include = {
            "submitted": app.status != "draft",
            "quoted": bool(app.quoted_at),
            "paid": bool(paid_at),
            "completed": bool(order and order.status == "closed"),
        }.get(kind, True)
        if not include:
            continue
        rows.append({
            "id": app.id,
            "displayId": (app.manager_panel or {}).get("number") or app.id[:8],
            "title": app.topic or app.work_type_name,
            "category": app.work_type_name,
            "status": app.status,
            "managerId": (app.manager_panel or {}).get("owner_id"),
            "amountRub": app.price_rub,
            "paidAt": paid_at,
            "createdAt": app.created_at,
        })
    rows.sort(key=lambda row: str(row.get("createdAt") or ""), reverse=True)
    return {"token": token, "rows": rows[:limit], "total": len(rows),
            "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz}}


@router.get("/finance/summary")
async def finance_summary(
    date_from: str = Query(default="", alias="from"),
    date_to: str = Query(default="", alias="to"),
    timezone_name: str = Query(default="", alias="timezone"),
    user: WebAppUser = Depends(owner_user),
):
    return owner_analytics.finance_summary(
        _st(), date_from=date_from or None, date_to=date_to or None,
        timezone_name=timezone_name or None,
    )


@router.get("/finance/operations")
async def finance_operations(
    date_from: str = Query(default="", alias="from"),
    date_to: str = Query(default="", alias="to"),
    timezone_name: str = Query(default="", alias="timezone"),
    kind: str = "all",
    user: WebAppUser = Depends(owner_user),
):
    return owner_analytics.finance_operations(
        _st(), date_from=date_from or None, date_to=date_to or None,
        timezone_name=timezone_name or None, kind=kind,
    )


@router.get("/finance/obligations")
async def finance_obligations(user: WebAppUser = Depends(owner_user)):
    return owner_analytics.finance_obligations(_st())


def _paid_for_accrual(accrual_id: str) -> int:
    return sum(
        int(part.get("amount_kopecks") or 0)
        for payout in getattr(_st(), "owner_manager_payouts", []) or []
        for part in payout.get("allocations", [])
        if part.get("accrual_id") == accrual_id
    )


@router.get("/finance/managers")
async def finance_managers(
    date_from: str = Query(default="", alias="from"),
    date_to: str = Query(default="", alias="to"),
    timezone_name: str = Query(default="", alias="timezone"),
    user: WebAppUser = Depends(owner_user),
):
    start, end, tz = _period_params(date_from or None, date_to or None, timezone_name or None)
    rows = []
    for manager in owner_model.manager_rows(_st()):
        manager_id = manager["id"]
        accruals = [
            row for row in getattr(_st(), "owner_accruals", []) or []
            if int(row.get("manager_id") or 0) == manager_id and row.get("state") != "reversed"
        ]
        accrued = sum(int(row.get("amount_kopecks") or 0) for row in accruals)
        paid = sum(_paid_for_accrual(row["id"]) for row in accruals)
        period_accrued = sum(
            int(row.get("amount_kopecks") or 0) for row in accruals
            if owner_model.in_period(row.get("created_at"), start, end)
        )
        period_paid = sum(
            int(row.get("amount_kopecks") or 0)
            for row in getattr(_st(), "owner_manager_payouts", []) or []
            if int(row.get("manager_id") or 0) == manager_id
            and owner_model.in_period(row.get("actual_at"), start, end)
        )
        rows.append({
            "id": manager_id, "name": manager["name"],
            "accrued_rub": round(accrued / 100, 2), "paid_rub": round(paid / 100, 2),
            "outstanding_rub": round(max(0, accrued - paid) / 100, 2),
            "period_accrued_rub": round(period_accrued / 100, 2),
            "period_paid_rub": round(period_paid / 100, 2),
            "accrual_count": len(accruals),
        })
    return {"rows": rows, "period": {"from": start.isoformat(), "to_exclusive": end.isoformat(), "timezone": tz}}


@router.post("/finance/manager-accruals")
async def create_manager_accrual(
    body: AccrualIn, request: Request, user: WebAppUser = Depends(owner_user),
):
    _manager_or_404(body.manager_id)
    try:
        start = date.fromisoformat(body.period_start[:10])
        end = date.fromisoformat(body.period_end[:10])
    except ValueError:
        _fail(422, "INVALID_PERIOD", "Укажите период начисления")
    if end < start:
        _fail(422, "INVALID_PERIOD", "Конец периода раньше начала")
    if body.basis_key:
        existing = next(
            (row for row in getattr(_st(), "owner_accruals", []) or []
             if row.get("basis_key") == body.basis_key and row.get("manager_id") == body.manager_id),
            None,
        )
        if existing:
            return {"accrual": existing, "idempotent": True}
    amount_kopecks = int(round(body.amount_rub * 100))
    duplicate = next(
        (row for row in getattr(_st(), "owner_accruals", []) or []
         if row.get("manager_id") == body.manager_id
         and row.get("amount_kopecks") == amount_kopecks
         and str(row.get("period_start"))[:10] == body.period_start[:10]
         and str(row.get("period_end"))[:10] == body.period_end[:10]
         and row.get("state") != "reversed"),
        None,
    )
    row = {
        "id": new_id("accrual_"), "manager_id": body.manager_id,
        "amount_kopecks": amount_kopecks, "basis_type": "manual",
        "basis_key": body.basis_key or None,
        "period_start": start.isoformat(), "period_end": end.isoformat(),
        "reason": body.reason.strip(), "due_at": body.due_at,
        "order_id": body.order_id or None, "stage": body.stage,
        "state": "accrued", "created_by": user.telegram_id,
        "created_at": now_iso(), "correction_of": None,
    }
    _st().owner_accruals.append(row)
    _audit(user, "manager_accrual.create", "manager_accrual", row["id"], body.reason,
           after={key: row[key] for key in ("manager_id", "amount_kopecks", "period_start", "period_end")})
    _save()
    return {"accrual": row, "duplicate_warning": bool(duplicate)}


@router.post("/finance/manager-accruals/{accrual_id}/correct")
async def correct_manager_accrual(
    accrual_id: str, body: AccrualCorrectIn, user: WebAppUser = Depends(owner_user),
):
    original = next(
        (row for row in getattr(_st(), "owner_accruals", []) or [] if row.get("id") == accrual_id),
        None,
    )
    if not original:
        _fail(404, "NOT_FOUND", "Начисление не найдено")
    amount = int(round(body.amount_rub * 100))
    paid = _paid_for_accrual(accrual_id)
    prior_corrections = sum(
        int(row.get("amount_kopecks") or 0)
        for row in getattr(_st(), "owner_accruals", []) or []
        if row.get("correction_of") == accrual_id and row.get("state") != "reversed"
    )
    remaining = int(original.get("amount_kopecks") or 0) + prior_corrections - paid
    if amount > max(0, remaining):
        _fail(422, "OVER_CORRECTION", "Корректировка превышает непогашенный остаток")
    row = {
        "id": new_id("accrual_"), "manager_id": original["manager_id"],
        "amount_kopecks": -amount, "basis_type": "correction",
        "basis_key": None, "period_start": original["period_start"],
        "period_end": original["period_end"], "reason": body.reason.strip(),
        "due_at": original.get("due_at"), "order_id": original.get("order_id"),
        "stage": original.get("stage"), "state": "accrued",
        "created_by": user.telegram_id, "created_at": now_iso(),
        "correction_of": accrual_id,
    }
    _st().owner_accruals.append(row)
    _audit(user, "manager_accrual.correct", "manager_accrual", accrual_id, body.reason,
           before={"amount_kopecks": original.get("amount_kopecks")},
           after={"correction_kopecks": -amount})
    _save()
    return {"correction": row}


@router.post("/finance/manager-payouts")
async def create_manager_payout(
    body: ManagerPayoutIn, request: Request, user: WebAppUser = Depends(owner_user),
):
    _manager_or_404(body.manager_id)
    actual_at = owner_model.parse_dt(body.actual_at)
    if not actual_at:
        _fail(422, "INVALID_DATE", "Укажите фактическую дату перевода")
    if body.external_ref:
        duplicate = next(
            (row for row in getattr(_st(), "owner_manager_payouts", []) or []
             if row.get("external_ref") == body.external_ref),
            None,
        )
        if duplicate:
            _fail(409, "DUPLICATE_PAYMENT", "Этот внешний референс уже использован")
    accruals = {str(row.get("id")): row for row in getattr(_st(), "owner_accruals", []) or []}
    allocations = []
    requested: dict[str, int] = defaultdict(int)
    total = 0
    for part in body.allocations:
        accrual = accruals.get(part.accrual_id)
        if not accrual or int(accrual.get("manager_id") or 0) != body.manager_id:
            _fail(422, "INVALID_ALLOCATION", "Начисление не принадлежит менеджеру")
        remaining = (
            int(accrual.get("amount_kopecks") or 0)
            - _paid_for_accrual(part.accrual_id)
            - requested[part.accrual_id]
        )
        amount = int(round(part.amount_rub * 100))
        if remaining <= 0 or amount > remaining:
            _fail(422, "OVERPAYMENT", "Сумма превышает непогашенный остаток начисления")
        requested[part.accrual_id] += amount
        allocations.append({"accrual_id": part.accrual_id, "amount_kopecks": amount})
        total += amount
    row = {
        "id": new_id("mpayout_"), "manager_id": body.manager_id,
        "amount_kopecks": total, "allocations": allocations,
        "actual_at": actual_at.isoformat(), "created_at": now_iso(),
        "recorded_at": now_iso(), "created_by": user.telegram_id,
        "external_ref": body.external_ref or None,
        "evidence": body.evidence or None, "state": "confirmed",
    }
    _st().owner_manager_payouts.append(row)
    _audit(user, "manager_payout.create", "manager_payout", row["id"], "Фактическая выплата",
           after={"manager_id": body.manager_id, "amount_kopecks": total,
                  "actual_at": actual_at.isoformat()})
    _save()
    return {"payout": row}


@router.get("/finance/expenses")
async def list_other_expenses(user: WebAppUser = Depends(owner_user)):
    rows = sorted(
        getattr(_st(), "owner_other_expenses", []) or [],
        key=lambda row: str(row.get("created_at") or ""), reverse=True,
    )
    return {"rows": rows}


@router.post("/finance/other-expenses")
async def create_other_expense(
    body: ExpenseIn, user: WebAppUser = Depends(owner_user),
):
    actual_at = owner_model.parse_dt(body.actual_at)
    if not actual_at:
        _fail(422, "INVALID_DATE", "Укажите дату расхода")
    row = {
        "id": new_id("expense_"), "title": body.title.strip(),
        "category": body.category.strip() or "Прочее",
        "amount_kopecks": int(round(body.amount_rub * 100)),
        "actual_at": actual_at.isoformat(),
        "paid_at": actual_at.isoformat() if body.state == "paid" else None,
        "state": body.state, "note": body.note.strip(),
        "created_by": user.telegram_id, "created_at": now_iso(),
        "direct": body.category.strip().lower() in {"проверки", "прямые затраты"},
    }
    _st().owner_other_expenses.append(row)
    _audit(user, "other_expense.create", "expense", row["id"], body.note or body.title,
           after={"amount_kopecks": row["amount_kopecks"], "state": body.state})
    _save()
    return {"expense": row}


def _new_code(st) -> str:
    used = {row.get("code") for row in getattr(st, "owner_campaigns", []) or []}
    used |= {row.get("code") for row in getattr(st, "owner_campaign_links", []) or []}
    for _ in range(20):
        code = secrets.token_urlsafe(9).replace("=", "")[:16]
        if code not in used:
            return code
    raise RuntimeError("cannot allocate campaign code")


def _validate_dates(starts_on: str, ends_on: str) -> None:
    try:
        start = date.fromisoformat(starts_on) if starts_on else None
        end = date.fromisoformat(ends_on) if ends_on else None
    except ValueError:
        _fail(422, "INVALID_DATE", "Дата кампании должна быть в формате YYYY-MM-DD")
    if start and end and end < start:
        _fail(422, "INVALID_DATE", "Конец кампании раньше начала")


CAMPAIGN_TRANSITIONS = {
    "draft": {"active", "paused", "ended", "archived"},
    "active": {"paused", "ended", "archived"},
    "paused": {"active", "ended", "archived"},
    "ended": {"archived"},
    "archived": set(),
}


def _campaign_view(st, campaign: dict) -> dict:
    links = [
        row for row in getattr(st, "owner_campaign_links", []) or []
        if row.get("campaign_id") == campaign.get("id")
    ]
    base = owner_model.owner_links_base()
    start_link = owner_model.bot_start_link(campaign.get("code") or "")
    for link in links:
        link["url"] = (
            f"{base}/r/{link['code']}" if link.get("mode") == "redirect" and base
            else owner_model.bot_start_link(link["code"])
        )
    return {**campaign, "direct_url": start_link, "links": links}


@router.get("/campaigns")
async def campaigns(user: WebAppUser = Depends(owner_user)):
    rows = [
        _campaign_view(_st(), row)
        for row in sorted(getattr(_st(), "owner_campaigns", []) or [],
                          key=lambda item: str(item.get("created_at") or ""), reverse=True)
    ]
    return {"campaigns": rows, "platforms": sorted(PLATFORMS)}


@router.post("/campaigns")
async def create_campaign(body: CampaignIn, user: WebAppUser = Depends(owner_user)):
    if body.platform not in PLATFORMS or body.state not in CAMPAIGN_STATES:
        _fail(422, "INVALID_CAMPAIGN", "Некорректная площадка или состояние")
    _validate_dates(body.starts_on, body.ends_on)
    row = {
        "id": new_id("campaign_"), "code": _new_code(_st()),
        "name": body.name.strip(), "platform": body.platform,
        "channel": body.channel.strip(), "starts_on": body.starts_on,
        "ends_on": body.ends_on, "budget_kopecks": (
            int(round(body.budget_rub * 100)) if body.budget_rub is not None else None
        ),
        "description": body.description.strip(), "state": body.state,
        "version": 1, "created_by": user.telegram_id,
        "created_at": now_iso(), "updated_at": now_iso(),
    }
    _st().owner_campaigns.append(row)
    _audit(user, "campaign.create", "campaign", row["id"], "Создание кампании",
           after={"name": row["name"], "state": row["state"]})
    _save()
    return {"campaign": _campaign_view(_st(), row)}


@router.patch("/campaigns/{campaign_id}")
async def update_campaign(
    campaign_id: str, body: CampaignPatch, user: WebAppUser = Depends(owner_user),
):
    row = next((item for item in getattr(_st(), "owner_campaigns", []) or []
                if item.get("id") == campaign_id), None)
    if not row:
        _fail(404, "NOT_FOUND", "Кампания не найдена")
    if int(row.get("version") or 0) != body.expected_version:
        _fail(409, "STALE_VERSION", "Кампания изменилась. Обновите экран", current_version=row.get("version"))
    before = {key: row.get(key) for key in ("name", "platform", "channel", "state", "starts_on", "ends_on")}
    if body.platform is not None and body.platform not in PLATFORMS:
        _fail(422, "INVALID_PLATFORM", "Некорректная площадка")
    if body.state is not None and body.state not in CAMPAIGN_STATES:
        _fail(422, "INVALID_STATE", "Некорректное состояние кампании")
    if body.state is not None and body.state != row.get("state"):
        if body.state not in CAMPAIGN_TRANSITIONS.get(str(row.get("state")), set()):
            _fail(409, "INVALID_TRANSITION", "Переход состояния кампании недоступен")
    if body.name is not None:
        row["name"] = body.name.strip()
    for key in ("platform", "channel", "description"):
        value = getattr(body, key)
        if value is not None:
            row[key] = value.strip()
    if body.starts_on is not None:
        row["starts_on"] = body.starts_on
    if body.ends_on is not None:
        row["ends_on"] = body.ends_on
    _validate_dates(row.get("starts_on") or "", row.get("ends_on") or "")
    if body.state is not None:
        row["state"] = body.state
    if body.budget_rub is not None:
        row["budget_kopecks"] = int(round(body.budget_rub * 100))
    row["version"] = int(row.get("version") or 0) + 1
    row["updated_at"] = now_iso()
    _audit(user, "campaign.update", "campaign", campaign_id, "Изменение кампании",
           before=before, after={key: row.get(key) for key in before})
    _save()
    return {"campaign": _campaign_view(_st(), row)}


@router.post("/campaigns/{campaign_id}/links")
async def create_campaign_link(
    campaign_id: str, body: LinkIn, user: WebAppUser = Depends(owner_user),
):
    campaign = next((row for row in getattr(_st(), "owner_campaigns", []) or []
                     if row.get("id") == campaign_id), None)
    if not campaign:
        _fail(404, "NOT_FOUND", "Кампания не найдена")
    if campaign.get("state") in {"ended", "archived"}:
        _fail(409, "CAMPAIGN_CLOSED", "Нельзя добавить ссылку в закрытую кампанию")
    valid_until = owner_model.parse_dt(body.valid_until) if body.valid_until else None
    if body.valid_until and not valid_until:
        _fail(422, "INVALID_DATE", "Некорректный срок действия ссылки")
    row = {
        "id": new_id("link_"), "campaign_id": campaign_id, "code": _new_code(_st()),
        "label": body.label.strip() or "Ссылка", "mode": body.mode,
        "state": "active", "valid_until": valid_until.isoformat() if valid_until else None,
        "version": 1, "created_by": user.telegram_id, "created_at": now_iso(),
    }
    _st().owner_campaign_links.append(row)
    _audit(user, "campaign_link.create", "campaign_link", row["id"], "Создание рекламной ссылки",
           after={"campaign_id": campaign_id, "mode": body.mode})
    _save()
    return {"link": row, "url": (
        f"{owner_model.owner_links_base()}/r/{row['code']}"
        if body.mode == "redirect" and owner_model.owner_links_base()
        else owner_model.bot_start_link(row["code"])
    )}


@router.post("/links/{link_id}/disable")
async def disable_campaign_link(link_id: str, user: WebAppUser = Depends(owner_user)):
    row = next((item for item in getattr(_st(), "owner_campaign_links", []) or []
                if item.get("id") == link_id), None)
    if not row:
        _fail(404, "NOT_FOUND", "Ссылка не найдена")
    if row.get("state") == "disabled":
        return {"link": row, "idempotent": True}
    row["state"] = "disabled"
    row["version"] = int(row.get("version") or 0) + 1
    _audit(user, "campaign_link.disable", "campaign_link", link_id, "Ссылка отключена")
    _save()
    return {"link": row}


@router.post("/campaigns/{campaign_id}/imports")
async def import_campaign_stats(
    campaign_id: str, body: ImportIn, user: WebAppUser = Depends(owner_user),
):
    campaign = next((row for row in getattr(_st(), "owner_campaigns", []) or []
                     if row.get("id") == campaign_id), None)
    if not campaign:
        _fail(404, "NOT_FOUND", "Кампания не найдена")
    preview = []
    for item in body.rows:
        try:
            day = date.fromisoformat(item.date[:10])
        except ValueError:
            _fail(422, "INVALID_DATE", "Строка импорта содержит некорректную дату",
                  field_errors={"date": item.date})
        key = item.external_key or f"{campaign_id}:{day.isoformat()}:{item.metric}:{item.link_id}"
        existing = next(
            (row for row in getattr(_st(), "owner_ad_stats", []) or []
             if row.get("external_key") == key and row.get("campaign_id") == campaign_id
             and row.get("metric") == item.metric and (row.get("link_id") or None) == (item.link_id or None)),
            None,
        )
        preview.append({
            "date": day.isoformat(), "metric": item.metric, "value": item.value,
            "external_key": key, "link_id": item.link_id or None,
            "existing": bool(existing), "existing_value": existing.get("value") if existing else None,
            "valid": True,
        })
    if not body.apply:
        return {"apply": False, "rows": preview,
                "summary": {"rows": len(preview), "updates": sum(row["existing"] for row in preview),
                            "new": sum(not row["existing"] for row in preview)}}
    applied = 0
    for item, row in zip(body.rows, preview):
        amount_kopecks = int(round(item.value * 100)) if item.metric == "spend" else None
        actual_at = f"{row['date']}T12:00:00+00:00"
        existing = next(
            (entry for entry in getattr(_st(), "owner_ad_stats", []) or []
             if entry.get("external_key") == row["external_key"] and entry.get("campaign_id") == campaign_id
             and entry.get("metric") == item.metric and (entry.get("link_id") or None) == (item.link_id or None)),
            None,
        )
        if existing:
            existing.update({
                "value": item.value, "amount_kopecks": amount_kopecks,
                "source": body.source, "state": "applied", "updated_at": now_iso(),
                "actual_at": actual_at,
            })
            existing["revision"] = int(existing.get("revision") or 1) + 1
        else:
            _st().owner_ad_stats.append({
                "id": new_id("adstat_"), "campaign_id": campaign_id,
                "link_id": item.link_id or None, "date": row["date"], "metric": item.metric,
                "value": item.value, "amount_kopecks": amount_kopecks,
                "external_key": row["external_key"], "source": body.source,
                "state": "applied", "revision": 1, "created_by": user.telegram_id,
                "created_at": now_iso(), "actual_at": actual_at,
            })
        applied += 1
    _audit(user, "campaign_import.apply", "campaign", campaign_id,
           f"Импорт {body.source}", after={"rows": applied})
    _save()
    return {"apply": True, "applied": applied, "rows": preview}


@public_router.get("/r/{code}")
async def campaign_redirect(code: str, request: Request):
    link = owner_model.link_by_code(_st(), code)
    campaign = None
    if link:
        campaign = next((row for row in getattr(_st(), "owner_campaigns", []) or []
                         if row.get("id") == link.get("campaign_id")), None)
    if not link or link.get("state") != "active" or not campaign or campaign.get("state") == "archived":
        return HTMLResponse(
            "<!doctype html><meta charset='utf-8'><title>Ссылка недоступна</title>"
            "<p>Эта рекламная ссылка отключена или не найдена.</p>",
            status_code=404,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    expires = owner_model.parse_dt(link.get("valid_until"))
    if expires and expires <= now_utc():
        return HTMLResponse(
            "<!doctype html><meta charset='utf-8'><p>Срок действия ссылки истёк.</p>",
            status_code=410, headers={"Cache-Control": "no-store"},
        )
    username = (settings.bot_username or "").strip().lstrip("@")
    if not username:
        return HTMLResponse(
            "<!doctype html><meta charset='utf-8'><p>Бот временно недоступен. Попробуйте позже.</p>",
            status_code=503, headers={"Cache-Control": "no-store"},
        )
    user_agent = (request.headers.get("user-agent") or "").lower()
    classification = "bot_suspected" if any(
        marker in user_agent
        for marker in ("bot", "crawler", "spider", "preview", "curl", "wget", "headless")
    ) else "eligible"
    token = secrets.token_urlsafe(24)[:48]
    click = {
        "id": new_id("click_"), "link_id": link["id"], "campaign_id": link["campaign_id"],
        "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
        "occurred_at": now_iso(), "classification": classification,
        "matched_start_event_id": None, "is_test": False,
    }
    _st().owner_ad_clicks.append(click)
    _save()
    return RedirectResponse(
        f"https://t.me/{username}?start={token}", status_code=303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def _report_params(body: ReportIn) -> dict[str, Any]:
    sections = [section for section in body.sections if section in owner_reports.SECTION_TITLES]
    if not sections:
        _fail(422, "NO_SECTIONS", "Выберите хотя бы один раздел")
    start, end, tz = _period_params(body.date_from or None, body.date_to or None, body.timezone_name)
    zone = ZoneInfo(tz)
    # Keep the requested calendar dates in the owner's timezone. Converting the
    # UTC boundary back to the local date prevents a Moscow report from silently
    # starting one day earlier (and ending one day earlier) in its own manifest.
    return {
        "name": body.name.strip(), "from": start.astimezone(zone).date().isoformat(),
        "to": end.astimezone(zone).date().isoformat(), "timezone": tz, "mode": body.mode,
        "as_of": body.as_of or end.isoformat(), "sections": sections, "format": body.format,
    }


def _report_public(row: dict) -> dict:
    return {
        key: row.get(key) for key in (
            "id", "name", "format", "state", "progress", "requested_at", "started_at",
            "finished_at", "expires_at", "bytes", "sha256", "safe_error", "params",
        )
    } | {"download_url": f"/api/superuser/reports/{row['id']}/download" if row.get("state") == "ready" else None}


@router.post("/reports", status_code=202)
async def create_report(
    body: ReportIn, request: Request, user: WebAppUser = Depends(owner_user),
):
    idem = (request.headers.get("idempotency-key") or "").strip()
    return await _create_report(body, user, idem)


async def _create_report(body: ReportIn, user: WebAppUser, idem: str = ""):
    params = _report_params(body)
    import hashlib as _hash
    import json as _json

    fingerprint = _hash.sha256(_json.dumps(params, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if idem:
        existing = next(
            (row for row in getattr(_st(), "owner_reports", []) or []
             if row.get("idempotency_key") == idem and row.get("requested_by") == user.telegram_id),
            None,
        )
        if existing:
            if existing.get("fingerprint") and existing["fingerprint"] != fingerprint:
                _fail(409, "IDEMPOTENCY_CONFLICT", "Ключ уже использован для другого отчёта")
            existing["fingerprint"] = fingerprint
            return {"report": _report_public(existing), "idempotent": True}
    report = {
        "id": new_id("report_"), "name": params["name"], "format": params["format"],
        "state": "queued", "progress": 0, "params": params,
        "requested_by": user.telegram_id, "requested_at": now_iso(),
        "started_at": None, "finished_at": None, "expires_at": owner_reports.expires_at(),
        "path": None, "bytes": None, "sha256": None, "safe_error": None,
        "idempotency_key": idem or None, "fingerprint": fingerprint,
    }
    _st().owner_reports.append(report)
    _audit(user, "report.create", "report", report["id"], params["name"])
    _save()
    report["state"] = "running"
    report["started_at"] = now_iso()
    report["progress"] = 25
    _save()
    try:
        sections = await asyncio.to_thread(owner_reports.collect_sections, _st(), params)
        artifact = await asyncio.to_thread(owner_reports.generate_artifact, report, sections, params)
        report.update({
            "state": "ready", "progress": 100, "finished_at": now_iso(),
            "path": artifact["path"], "bytes": artifact["bytes"], "sha256": artifact["sha256"],
        })
        if body.save_template:
            template = {
                "id": new_id("template_"), "name": body.name.strip(),
                "params": params, "created_by": user.telegram_id, "created_at": now_iso(),
            }
            _st().owner_report_templates.append(template)
        _audit(user, "report.ready", "report", report["id"], params["name"],
               after={"bytes": report["bytes"], "format": params["format"]})
    except Exception as exc:
        report.update({
            "state": "failed", "finished_at": now_iso(),
            "safe_error": f"{type(exc).__name__}: {str(exc)[:300]}",
        })
        _audit(user, "report.failed", "report", report["id"], params["name"],
               result="failed", after={"error": report["safe_error"]})
    _save()
    return {"report": _report_public(report)}


@router.get("/reports")
async def list_reports(user: WebAppUser = Depends(owner_user)):
    rows = sorted(
        getattr(_st(), "owner_reports", []) or [],
        key=lambda row: str(row.get("requested_at") or ""), reverse=True,
    )
    for row in rows:
        expires = owner_model.parse_dt(row.get("expires_at"))
        if row.get("state") == "ready" and expires and expires <= now_utc():
            row["state"] = "expired"
    return {"reports": [_report_public(row) for row in rows[:100]]}


@router.post("/reports/{report_id}/cancel")
async def cancel_report(report_id: str, user: WebAppUser = Depends(owner_user)):
    row = next((item for item in getattr(_st(), "owner_reports", []) or []
                if item.get("id") == report_id), None)
    if not row:
        _fail(404, "NOT_FOUND", "Отчёт не найден")
    if row.get("state") not in {"queued", "running"}:
        _fail(409, "NOT_CANCELLABLE", "Отчёт уже завершён")
    row["state"] = "cancelled"
    row["finished_at"] = now_iso()
    _audit(user, "report.cancel", "report", report_id, "Отмена отчёта")
    _save()
    return {"report": _report_public(row)}


@router.post("/reports/{report_id}/retry", status_code=202)
async def retry_report(report_id: str, user: WebAppUser = Depends(owner_user)):
    original = next((item for item in getattr(_st(), "owner_reports", []) or []
                     if item.get("id") == report_id), None)
    if not original:
        _fail(404, "NOT_FOUND", "Отчёт не найден")
    params = dict(original.get("params") or {})
    body = ReportIn(
        name=params.get("name") or original.get("name") or "Повтор отчёта",
        date_from=params.get("from") or "", date_to=params.get("to") or "",
        timezone_name=params.get("timezone"), mode=params.get("mode") or "calendar",
        as_of=params.get("as_of"), sections=params.get("sections") or [],
        format=params.get("format") or original.get("format") or "xlsx",
    )
    return await _create_report(body, user)


@router.get("/reports/{report_id}/download")
async def download_report(report_id: str, user: WebAppUser = Depends(owner_user)):
    row = next((item for item in getattr(_st(), "owner_reports", []) or []
                if item.get("id") == report_id), None)
    if not row:
        _fail(404, "NOT_FOUND", "Отчёт не найден")
    if row.get("state") != "ready":
        _fail(409, "NOT_READY", "Отчёт ещё не готов")
    expires = owner_model.parse_dt(row.get("expires_at"))
    if expires and expires <= now_utc():
        row["state"] = "expired"
        _save()
        _fail(410, "EXPIRED", "Срок действия отчёта истёк")
    path = Path(str(row.get("path") or "")).resolve()
    root = owner_reports.report_root().resolve()
    if not path.is_file() or root not in path.parents:
        _fail(404, "NOT_FOUND", "Файл отчёта не найден")
    _audit(user, "report.download", "report", report_id, "Скачивание отчёта")
    _save()
    media = {
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "csv": "application/zip", "json": "application/json", "pdf": "application/pdf",
    }.get(str(row.get("format")), "application/octet-stream")
    suffix = "csv.zip" if row.get("format") == "csv" else str(row.get("format"))
    return FileResponse(
        path, media_type=media,
        filename=f"{row.get('name') or 'owner-report'}.{suffix}",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/report-templates")
async def list_templates(user: WebAppUser = Depends(owner_user)):
    return {"templates": list(reversed(getattr(_st(), "owner_report_templates", []) or []))}


@router.post("/report-templates")
async def create_template(body: TemplateIn, user: WebAppUser = Depends(owner_user)):
    row = {
        "id": new_id("template_"), "name": body.name.strip(), "params": body.params,
        "created_by": user.telegram_id, "created_at": now_iso(),
    }
    _st().owner_report_templates.append(row)
    _audit(user, "report_template.create", "report_template", row["id"], row["name"])
    _save()
    return {"template": row}


@router.get("/messages")
async def owner_messages(user: WebAppUser = Depends(owner_user)):
    reads = set((owner_model.settings_document(_st()).get("_message_reads") or []))
    rows = []
    for row in getattr(_st(), "owner_messages", []) or []:
        if row.get("recipient") == "administrator":
            continue  # mirrored in admin_owner_thread
        rows.append({**row, "read": bool(row.get("read") or row.get("id") in reads)})
    for row in getattr(_st(), "admin_owner_thread", []) or []:
        row_id = f"admin:{row.get('time')}:{row.get('issueId') or ''}"
        rows.append({
            "id": row_id,
            "sender": "owner" if row.get("who") == "owner" else "administrator",
            "text": row.get("text") or "",
            "time": row.get("time") or "", "row": row.get("row") or "",
            "read": row_id in reads or str(row.get("issueId") or "") in reads,
        })
    rows.sort(key=lambda row: str(row.get("time") or ""))
    return {
        "messages": rows,
        "unread": sum(1 for row in rows if row.get("sender") != "owner" and not row.get("read")),
        "managers": owner_model.manager_rows(_st()),
    }


@router.post("/messages")
async def send_owner_message(body: MessageIn, user: WebAppUser = Depends(owner_user)):
    if body.to == "manager":
        if body.manager_id is None:
            _fail(422, "MANAGER_REQUIRED", "Выберите менеджера")
        _manager_or_404(body.manager_id)
        from bot.manager_workspace_api import workspace

        data = workspace(body.manager_id)
        data.setdefault("messages", []).append({
            "id": new_id("msg_"), "sender": user.telegram_id,
            "text": body.text.strip(), "time": now_iso(), "files": [],
            "read": False, "row": body.row or "",
        })
    row = {
        "id": new_id("msg_"), "sender": "owner", "owner_id": user.telegram_id,
        "recipient": body.to, "manager_id": body.manager_id,
        "text": body.text.strip(), "time": now_iso(), "row": body.row or "",
        "read": False,
    }
    _st().owner_messages.append(row)
    if body.to == "administrator":
        _st().admin_owner_thread.append({
            "issueId": row["id"], "row": body.row, "who": "owner",
            "text": body.text.strip(), "time": row["time"],
        })
    _audit(user, "message.send", "owner_message", row["id"], "Сообщение сотруднику",
           after={"to": body.to, "manager_id": body.manager_id})
    _save()
    return {"message": row}


class MessageReadIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


@router.post("/messages/read")
async def read_owner_messages(body: MessageReadIn, user: WebAppUser = Depends(owner_user)):
    settings_doc = dict(getattr(_st(), "owner_settings", {}) or {})
    reads = set(settings_doc.get("_message_reads") or [])
    known = {
        str(row.get("id")) for row in getattr(_st(), "owner_messages", []) or []
    } | {
        f"admin:{row.get('time')}:{row.get('issueId') or ''}"
        for row in getattr(_st(), "admin_owner_thread", []) or []
    } | {
        str(row.get("issueId") or "") for row in getattr(_st(), "admin_owner_thread", []) or []
    }
    reads |= {value for value in body.ids if value in known}
    settings_doc["_message_reads"] = sorted(reads)[-5000:]
    _st().owner_settings = settings_doc
    _save()
    return {"ok": True}


@router.get("/audit")
async def owner_audit(
    limit: int = Query(default=200, ge=1, le=1000), kind: str = "all",
    user: WebAppUser = Depends(owner_user),
):
    rows: list[dict[str, Any]] = []
    if kind in {"all", "owner"}:
        rows.extend({**row, "kind": "owner"} for row in getattr(_st(), "owner_audit", []) or [])
    if kind in {"all", "settings"}:
        rows.extend({**row, "kind": "settings"} for row in owner_model.settings_audit(_st()))
    if kind in {"all", "staff"}:
        try:
            from bot.staff_access import list_access_audit

            rows.extend({**row, "kind": "staff"} for row in list_access_audit(actor_id=user.telegram_id, limit=limit))
        except Exception:
            pass
    if kind in {"all", "operations"}:
        for app in _st().applications.values():
            for entry in (app.manager_panel or {}).get("audit", []):
                rows.append({
                    "kind": "operations", "event_id": f"{app.id}:{entry.get('at')}",
                    "occurred_at": entry.get("at"), "actor_id": entry.get("manager_id"),
                    "action": "crm.audit", "entity_type": "application", "entity_id": app.id,
                    "reason": entry.get("text") or "", "result": "success",
                })
    rows.sort(key=lambda row: str(row.get("occurred_at") or ""), reverse=True)
    return {"events": rows[:limit], "appendOnly": True}


@router.get("/audit/{event_id}")
async def owner_audit_detail(event_id: str, user: WebAppUser = Depends(owner_user)):
    row = next((item for item in getattr(_st(), "owner_audit", []) or []
                if item.get("event_id") == event_id), None)
    if not row:
        _fail(404, "NOT_FOUND", "Событие аудита не найдено")
    return {"event": row}


def _health_item(name: str, status: str, detail: str = "", **extra) -> dict:
    return {"name": name, "status": status, "detail": detail,
            "measured_at": now_iso(), **extra}


@router.get("/system/health")
async def system_health(user: WebAppUser = Depends(owner_user)):
    from bot import crm_db

    items = [_health_item("Backend", "healthy", "API отвечает")]
    if crm_db.crm_pg_enabled():
        try:
            await asyncio.to_thread(crm_db.init_crm_db)
            items.append(_health_item("CRM PostgreSQL", "healthy", "подключение инициализировано"))
        except Exception as exc:
            items.append(_health_item("CRM PostgreSQL", "unavailable", str(exc)[:200]))
    else:
        items.append(_health_item("CRM PostgreSQL", "unknown", "CRM_DATABASE_URL не настроен"))
    if settings.ufs_enabled:
        try:
            from bot.ufs_admin_api import _ufs_get

            payload = await asyncio.to_thread(_ufs_get, "/admin/health")
            items.append(_health_item("File Service", "healthy", str(payload)[:300]))
            if crm_db.crm_pg_enabled():
                from bot.telegram_file_archive import archive_status

                archive = await asyncio.to_thread(archive_status)
                items.append(_health_item(
                    "Архив вложений Telegram", "degraded" if archive["pending"] or archive["processing"] else "healthy",
                    f"Сохранено {archive['ready']}, ожидают {archive['pending']}, "
                    f"копируются {archive['processing']}, повтор после ошибки {archive['retrying']}",
                    archive=archive,
                ))
        except Exception as exc:
            items.append(_health_item("File Service", "unavailable", str(exc)[:200]))
    else:
        items.append(_health_item(
            "File Service", "unknown",
            "Файловый сервис отключён в настройках (UFS_ENABLED=0)",
        ))
    items.append(_health_item(
        "Аналитика", "healthy",
        "Расчёт по запросу в API",
    ))
    reports = getattr(_st(), "owner_reports", []) or []
    items.append(_health_item(
        "Report queue",
        "degraded" if any(row.get("state") == "failed" for row in reports) else "healthy",
        f"queued={sum(1 for row in reports if row.get('state') == 'queued')}, "
        f"running={sum(1 for row in reports if row.get('state') == 'running')}, "
        f"failed={sum(1 for row in reports if row.get('state') == 'failed')}",
    ))
    from bot.owner_backup_control import status as backup_status
    infrastructure = backup_status()
    items.extend(infrastructure.get("items", []))
    if infrastructure.get("stale"):
        items.append(_health_item("Мониторинг серверов", "unknown", "Данные старше трёх минут"))
    statuses = {item["status"] for item in items}
    overall = "healthy"
    if statuses & {"unavailable", "degraded"}:
        overall = "degraded"
    elif "unknown" in statuses:
        overall = "unknown"
    return {"items": items, "overall": overall, "as_of": now_iso()}



def _ufs_unavailable() -> None:
    _fail(503, "UFS_UNAVAILABLE", "Файловый сервис отключён или не настроен")


@router.get("/system/ufs/jobs")
async def ufs_jobs(user: WebAppUser = Depends(owner_user)):
    if not settings.ufs_enabled:
        _ufs_unavailable()
    try:
        from bot.ufs_admin_api import _ufs_get

        return await asyncio.to_thread(_ufs_get, "/admin/jobs")
    except Exception:
        _ufs_unavailable()


@router.get("/system/ufs/quarantine")
async def ufs_quarantine(user: WebAppUser = Depends(owner_user)):
    if not settings.ufs_enabled:
        _ufs_unavailable()
    try:
        from bot.ufs_admin_api import _ufs_get

        payload = await asyncio.to_thread(_ufs_get, "/admin/audit?limit=100")
        items = payload.get("items", []) if isinstance(payload, dict) else payload if isinstance(payload, list) else []
        files = [
            {
                "file_id": row.get("entity_id") or row.get("id"),
                "security_state": row.get("outcome") or "unknown",
                "action": row.get("action"),
                "at": row.get("at"),
            }
            for row in items
            if row.get("outcome") in {"blocked", "scan_error"}
            or "quarantine" in str(row.get("action") or "")
        ]
        return {"files": files, "source": "ufs_audit"}
    except Exception:
        _ufs_unavailable()


def _ufs_post(path: str, payload: dict | None = None) -> dict:
    import httpx

    base = settings.ufs_base_url.rstrip("/")
    with httpx.Client(timeout=30.0) as client:
        response = client.post(
            f"{base}/internal/v1{path}", json=payload or {},
            headers={"X-File-Service-Token": settings.ufs_internal_auth_key},
        )
        if response.status_code >= 400:
            raise HTTPException(response.status_code, "Сервис файлов отклонил операцию")
        return response.json()


@router.post("/system/ufs/jobs/{job_id}/retry")
async def retry_ufs_job(job_id: str, user: WebAppUser = Depends(owner_user)):
    if not settings.ufs_enabled:
        _ufs_unavailable()
    try:
        result = await asyncio.to_thread(_ufs_post, f"/admin/jobs/{job_id}/retry", {})
    except HTTPException:
        raise
    except Exception:
        _ufs_unavailable()
    _audit(user, "ufs.job.retry", "ufs_job", job_id, "Повтор задания UFS")
    _save()
    return result


@router.post("/system/ufs/quarantine/{file_id}/rescan")
async def rescan_ufs_file(file_id: str, user: WebAppUser = Depends(owner_user)):
    if not settings.ufs_enabled:
        _ufs_unavailable()
    try:
        result = await asyncio.to_thread(
            _ufs_post, "/admin/maintenance",
            {"kind": "rescan", "scope": file_id, "dry_run": False},
        )
    except HTTPException:
        raise
    except Exception:
        _ufs_unavailable()
    _audit(user, "ufs.quarantine.rescan", "ufs_file", file_id, "Повторное сканирование")
    _save()
    return result


@router.get("/system/backups")
async def list_backups(user: WebAppUser = Depends(owner_user)):
    from bot import owner_backup_control as control
    data = control.status()
    return {"backups": data.get("backups", []), "jobs": control.jobs(),
            "stale": data.get("stale", False), "standby": data.get("standby", {})}


def _queue_backup(action, user, snapshot="", upload_id=""):
    from bot.owner_backup_control import enqueue
    job = enqueue(action, user.telegram_id, snapshot, upload_id)
    _audit(user, "backup." + action, "backup", snapshot or job["id"],
           "Операция серверного резервирования", after={"job_id": job["id"]})
    _save()
    return {"job": job}


@router.post("/system/backups", status_code=202)
async def create_backup(user: WebAppUser = Depends(owner_user)):
    return _queue_backup("create", user)


@router.post("/system/backups/resume", status_code=202)
async def resume_backup_sync(user: WebAppUser = Depends(owner_user)):
    return _queue_backup("resume", user)


async def backup_upload_user(request: Request):
    from bot.crm_unit_of_work import transaction
    async with transaction(scope=set()):
        return await owner_user(request)


@router.post("/system/backups/upload", status_code=202)
async def upload_backup(request: Request, user: WebAppUser = Depends(backup_upload_user)):
    from bot import owner_backup_control as control
    from bot.owner_access_api import _fresh_owner_session
    from uuid import uuid4
    _fresh_owner_session(request)
    if control.status().get("stale"):
        raise HTTPException(503, "Сервис резервирования недоступен")
    upload_id = uuid4().hex
    path = control.ROOT / "uploads" / (upload_id + ".tar.gz")
    size = 0
    try:
        with path.open("xb") as destination:
            async for chunk in request.stream():
                size += len(chunk)
                if size > control.MAX_UPLOAD:
                    raise HTTPException(413, "Максимальный размер архива 24 МиБ")
                destination.write(chunk)
        path.chmod(0o640)
        from bot.crm_unit_of_work import transaction
        async with transaction(scope=set()):
            return _queue_backup("import", user, upload_id=upload_id)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


@router.get("/system/backups/jobs/{job_id}/download")
async def download_backup(job_id: str, request: Request, user: WebAppUser = Depends(owner_user)):
    from bot import owner_backup_control as control
    from bot.owner_access_api import _fresh_owner_session
    _fresh_owner_session(request)
    if not control.JOB_ID.fullmatch(job_id):
        raise HTTPException(404, "Архив не найден")
    job = control.read_json(control.ROOT / "jobs" / (job_id + ".json"), {})
    path = control.ROOT / "exports" / (job_id + ".tar.gz")
    if job.get("state") != "ready" or job.get("action") != "export" or not path.is_file():
        raise HTTPException(404, "Архив ещё не готов или срок хранения истёк")
    return FileResponse(path, filename=f"crm-{job['snapshot']}.tar.gz", media_type="application/gzip",
                        headers={"Cache-Control": "no-store"})


class BackupRestoreIn(BaseModel):
    confirmation: str


@router.post("/system/backups/{backup_id}/restore", status_code=202)
async def restore_backup(backup_id: str, body: BackupRestoreIn, request: Request,
                         user: WebAppUser = Depends(owner_user)):
    from bot.owner_access_api import _fresh_owner_session
    _fresh_owner_session(request)
    if body.confirmation != "ВОССТАНОВИТЬ РЕЗЕРВ":
        raise HTTPException(422, "Введите ВОССТАНОВИТЬ РЕЗЕРВ для подтверждения")
    return _queue_backup("restore", user, backup_id)


@router.post("/system/backups/{backup_id}/verify", status_code=202)
async def verify_backup(backup_id: str, user: WebAppUser = Depends(owner_user)):
    return _queue_backup("verify", user, backup_id)


@router.post("/system/backups/{backup_id}/export", status_code=202)
async def export_backup(backup_id: str, request: Request, user: WebAppUser = Depends(owner_user)):
    from bot.owner_access_api import _fresh_owner_session
    _fresh_owner_session(request)
    return _queue_backup("export", user, backup_id)


def _validate_setting(key: str, value: Any) -> Any:
    if key not in owner_model.OWNER_SETTINGS_DEFAULTS:
        _fail(422, "UNKNOWN_SETTING", "Настройка недоступна")
    if key == "timezone":
        try:
            ZoneInfo(str(value))
        except Exception:
            _fail(422, "INVALID_TIMEZONE", "Неизвестный часовой пояс")
        return str(value)
    if key == "notifications_enabled":
        if not isinstance(value, bool):
            _fail(422, "INVALID_SETTING", "Ожидается true/false")
        return value
    if isinstance(value, bool):
        _fail(422, "INVALID_SETTING", "Ожидается число")
    try:
        number = float(value)
    except (TypeError, ValueError):
        _fail(422, "INVALID_SETTING", "Ожидается число")
    ranges = {
        "observation_days": (1, 365), "min_sample": (1, 10000),
        "conversion_delta_pp": (0, 100), "low_margin_percent": (0, 100),
        "report_ttl_days": (1, 365), "telemetry_retention_days": (1, 3650),
        "analytics_aggregate_retention_days": (30, 36500),
        "finance_retention_days": (30, 36500),
    }
    low, high = ranges[key]
    if not low <= number <= high:
        _fail(422, "INVALID_SETTING", f"Допустимый диапазон: {low}–{high}")
    return int(number) if number.is_integer() and key != "conversion_delta_pp" else number


@router.get("/settings")
async def owner_settings(user: WebAppUser = Depends(owner_user)):
    return {
        "values": owner_model.settings_public(_st()),
        "labels": owner_model.OWNER_SETTINGS_LABELS,
        "defaults": owner_model.OWNER_SETTINGS_DEFAULTS,
        "version": int(owner_model.settings_document(_st()).get("_version") or 0),
        "audit": owner_model.settings_audit(_st()),
    }


@router.patch("/settings/{key}")
async def patch_owner_setting(
    key: str, body: SettingPatch, user: WebAppUser = Depends(owner_user),
):
    if key != body.key:
        _fail(422, "KEY_MISMATCH", "Ключ настройки не совпадает")
    current = owner_model.settings_document(_st())
    version = int(current.get("_version") or 0)
    if version != body.expected_version:
        _fail(409, "STALE_VERSION", "Настройки изменились. Обновите экран", current_version=version)
    value = _validate_setting(key, body.value)
    before = current.get(key)
    stored = dict(getattr(_st(), "owner_settings", {}) or {})
    stored[key] = value
    stored["_version"] = version + 1
    _st().owner_settings = stored
    if not hasattr(_st(), "owner_settings_audit"):
        _st().owner_settings_audit = []
    _st().owner_settings_audit.append({
        "actor_id": user.telegram_id, "key": key, "before": before, "after": value,
        "version": version + 1, "reason": body.reason.strip(), "occurred_at": now_iso(),
    })
    _audit(user, "settings.update", "system_policy", key, body.reason,
           before={key: before}, after={key: value})
    _save()
    return {
        "values": owner_model.settings_public(_st()),
        "version": version + 1,
    }


async def telemetry_user(request: Request) -> WebAppUser:
    from bot.webapp_auth import (
        dev_admin_from_headers, dev_customer_from_headers, dev_user_from_headers,
        parse_init_data,
    )
    from bot.webapp_auth import init_data_from_request as _init_data_from_request

    user = (
        dev_admin_from_headers(dict(request.headers))
        or dev_user_from_headers(dict(request.headers))
        or dev_customer_from_headers(dict(request.headers))
    )
    if user:
        return user
    user = parse_init_data(_init_data_from_request(request))
    if not user:
        raise HTTPException(401, "Откройте Mini App через Telegram")
    return user


@router.post("/telemetry/events")
async def telemetry_events(
    body: TelemetryBatchIn, user: WebAppUser = Depends(telemetry_user),
):
    if not (settings.owner_analytics_secret or "").strip():
        _fail(503, "TELEMETRY_UNAVAILABLE", "Сбор телеметрии не настроен")
    is_test = is_internal_telegram_id(_st(), user.telegram_id)
    accepted, duplicates, rejected = [], [], []
    for event in body.events:
        try:
            result = record_product_event(
                _st(), telegram_id=user.telegram_id, event_name=event.event_name,
                properties=event.properties, occurred_at=event.occurred_at,
                session_id=event.session_id, attempt_id=event.attempt_id,
                request_key=event.request_key, screen_id=event.screen_id,
                action_id=event.action_id, ui_version=event.ui_version,
                result=event.result, is_test=is_test, external_id=event.event_id,
            )
        except (ValueError, RuntimeError) as exc:
            rejected.append({"event_id": event.event_id, "reason": str(exc)[:160]})
            continue
        if result.get("status") == "duplicate":
            duplicates.append(result["event_id"])
        else:
            accepted.append(result["event_id"])
    return {"accepted": accepted, "duplicate": duplicates, "rejected": rejected}
