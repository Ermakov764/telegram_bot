"""Восстановление цены и реквизитов из переписки (старый store)."""

from __future__ import annotations

import re

from typing import TYPE_CHECKING

from bot.storage import ApplicationDraft

if TYPE_CHECKING:
    from bot.storage import MemoryStore


def _quote_log_rows(app: ApplicationDraft, mem: "MemoryStore") -> list[dict]:
    """Сообщения kind=quote по заявке (manager_out и legacy customer_inbox)."""
    rows: list[dict] = []
    for m in mem.manager_inbox:
        if m.get("application_id") != app.id:
            continue
        if m.get("type") not in ("message", "manager_out"):
            continue
        if m.get("kind") != "quote":
            continue
        rows.append(m)
    for m in mem.customer_inbox.get(app.customer_telegram_id, []):
        if m.get("application_id") != app.id:
            continue
        if m.get("kind") != "quote":
            continue
        rows.append(m)
    rows.sort(key=lambda x: x.get("at") or "")
    return rows


def backfill_quote_fields(app: ApplicationDraft, mem: "MemoryStore") -> bool:
    """Заполнить price_rub / payment_requisites из сообщения kind=quote. Возвращает changed."""
    migrated = False
    if app.status == "quote_sent" and app.price_rub:
        app.status = "awaiting_requisites"
        app.quote_acceptance_required = False
        migrated = True
    if app.status == "awaiting_requisites" and app.price_rub and (app.payment_requisites or "").strip():
        app.status = "awaiting_payment"
        app.quote_acceptance_required = False
        mem.complete_tasks(app.id, task_types={"send_requisites"})
        migrated = True
    if app.status not in ("awaiting_payment", "awaiting_price"):
        return migrated
    if app.price_rub and (app.payment_requisites or "").strip():
        return migrated
    changed = False
    for row in reversed(_quote_log_rows(app, mem)):
        text = (row.get("text") or "").strip()
        if not text:
            continue
        if not app.price_rub:
            m = re.search(r"(\d[\d\s]*)\s*₽", text)
            if m:
                digits = m.group(1).replace(" ", "")
                if digits.isdigit():
                    app.price_rub = int(digits)
                    changed = True
        if not (app.payment_requisites or "").strip() and "Реквизиты:" in text:
            tail = text.split("Реквизиты:", 1)[-1]
            tail = tail.split("Оплата", 1)[0].strip()
            if tail:
                app.payment_requisites = tail[:2000]
                changed = True
        break
    return changed