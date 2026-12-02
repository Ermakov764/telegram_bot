"""Восстановление цены и реквизитов из переписки (старый store)."""

from __future__ import annotations

import re

from typing import TYPE_CHECKING

from bot.storage import ApplicationDraft

if TYPE_CHECKING:
    from bot.storage import MemoryStore


def backfill_quote_fields(app: ApplicationDraft, mem: "MemoryStore") -> bool:
    """Заполнить price_rub / payment_requisites из сообщения kind=quote. Возвращает changed."""
    if app.status not in ("awaiting_payment", "awaiting_price"):
        return False
    if app.price_rub and (app.payment_requisites or "").strip():
        return False
    changed = False
    for row in reversed(mem.client_messages_for_app(app.id)):
        if row.get("kind") != "quote":
            continue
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