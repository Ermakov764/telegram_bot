"""Статусы заявки с учётом payment_verify (MVP)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bot.status_catalog import STATUS_RU
from bot.storage import ApplicationDraft, store as default_store

if TYPE_CHECKING:
    from bot.storage import MemoryStore


def application_status_label(
    app: ApplicationDraft, mem: "MemoryStore | None" = None
) -> str:
    mem = mem or default_store
    if app.status == "awaiting_payment" and mem.has_open_payment_verify(app.id):
        return STATUS_RU.get("payment_verification", "на проверке оплаты")
    return STATUS_RU.get(app.status, app.status)


def application_status_key(
    app: ApplicationDraft, mem: "MemoryStore | None" = None
) -> str:
    mem = mem or default_store
    if app.status == "awaiting_payment" and mem.has_open_payment_verify(app.id):
        return "payment_verification"
    return app.status