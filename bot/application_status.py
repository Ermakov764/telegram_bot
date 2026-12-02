"""Статусы заявки с учётом payment_verify (MVP)."""

from __future__ import annotations

from bot.formatting import STATUS_RU, status_label
from bot.storage import ApplicationDraft, store


def application_status_label(app: ApplicationDraft) -> str:
    if app.status == "awaiting_payment" and store.has_open_payment_verify(app.id):
        return STATUS_RU.get("payment_verification", "на проверке оплаты")
    return status_label(app.status)


def application_status_key(app: ApplicationDraft) -> str:
    if app.status == "awaiting_payment" and store.has_open_payment_verify(app.id):
        return "payment_verification"
    return app.status