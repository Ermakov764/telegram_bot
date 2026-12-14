"""Administrative workflows separated from HTTP routing."""

from __future__ import annotations
from bot import admin_panel_list, manager_panel as panel, storage

from bot.domain_errors import DomainError, ErrorCode


async def admin_finance_operations(manager_id, kind, search, user):
    ops = admin_panel_list.finance_operations(storage.store, manager_id=manager_id, kind=kind)
    q = (search or "").strip().lower()
    if q:
        ops = [
            item
            for item in ops
            if q
            in " ".join(
                [
                    item["appId"],
                    item["row"].get("title") or "",
                    item["row"].get("managerId") or "",
                    item["state"],
                ]
            ).lower()
        ]
    return {"operations": ops, "typeLabels": admin_panel_list.FINANCE_TYPE_LABELS}


async def admin_payouts(user):
    rows = []
    for payout in reversed(storage.store.executor_payouts[-200:]):
        statement = payout.get("statement_payload") or payout.get("statement") or {}
        rows.append(
            {
                "payout_id": payout.get("id"),
                "order_id": payout.get("order_id"),
                "executor_id": payout.get("executor_id"),
                "status": payout.get("status"),
                "amount_kopecks": payout.get("amount_kopecks"),
                "statement": statement,
            }
        )
    return {"rows": rows}


async def admin_payout_statement(order_id, user):
    statement = storage.store.payout_statement(order_id)
    if not statement:
        raise DomainError(ErrorCode.NOT_FOUND, "Ведомость не найдена")
    return statement


async def admin_payout_adjustment(order_id, body, user):
    statement, error = storage.store.add_payout_adjustment(
        order_id,
        body.kind,
        body.amount_kopecks,
        body.reason,
        actor_id=user.telegram_id,
        actor_role="administrator",
        payout_id=body.payout_id,
    )
    if not statement:
        raise DomainError(ErrorCode.CONFLICT, error or "Корректировка недоступна")
    return statement


async def admin_payout_status(order_id, body, user):
    statement, error = storage.store.set_payout_statement_status(
        order_id,
        body.status,
        actor_id=user.telegram_id,
        actor_role="administrator",
        reason=body.reason,
    )
    if not statement:
        raise DomainError(ErrorCode.CONFLICT, error or "Смена статуса недоступна")
    return statement


async def admin_finance_note(app_id, body, user):
    storage.store.admin_finance_notes[app_id] = body.text.strip()
    app = storage.store.applications.get(app_id)
    if app:
        panel.audit(app, user.telegram_id, f"Комментарий к сверке: {body.text.strip()[:120]}")
    storage.store.save()
    return {"ok": True, "text": body.text.strip()}


async def admin_request_finance(app_id, user):
    from bot.manager_panel import file_catalog

    app = storage.store.applications.get(app_id)
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    order = storage.store.order_for_application(app.id)
    assigned = panel.owner(storage.store, app) or user.telegram_id
    row, _, _, _ = panel.row_projection(storage.store, app, assigned, admin_view=True)
    catalog = file_catalog(storage.store, app)
    receipts = [
        {
            "id": key,
            "name": meta.get("name") or key,
            "category": meta.get("category"),
            "size": int(meta.get("size") or 0),
        }
        for key, meta in catalog.items()
        if meta.get("category") == "payment"
    ]
    stages = []
    for index, stage in enumerate(app.payment_stages or []):
        stages.append(
            {
                "index": index,
                "name": stage.get("name") or f"Этап {index + 1}",
                "price": stage.get("price_rub") or 0,
                "paid": bool(stage.get("paid_at")),
                "paidOut": bool(stage.get("paid_out_at")),
            }
        )
    return {
        "row": {
            "id": app.id,
            "status": row.get("status"),
            "statusLabel": admin_panel_list.STATUS_LABELS.get(row.get("status"), row.get("status")),
            "amount": row.get("amount") or 0,
            "managerId": row.get("managerId"),
        },
        "receipts": receipts,
        "stages": stages,
        "orderStatus": order.status if order else None,
        "verifyOpen": storage.store.has_open_payment_verify(app.id),
        "financeNote": (getattr(storage.store, "admin_finance_notes", {}) or {}).get(app.id, ""),
    }
