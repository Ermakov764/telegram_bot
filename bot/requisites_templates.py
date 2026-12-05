"""Шаблоны реквизитов для формы оплаты (per manager)."""

from __future__ import annotations

from uuid import uuid4

from bot.config import settings
from bot.storage import MemoryStore, utc_now_iso


def _builtin_defaults() -> list[dict[str, str]]:
    env = (settings.payment_requisites_template or "").strip()
    if env:
        return [{"title": "Основной", "body": env}]
    return [
        {
            "title": "СБП",
            "body": (
                "СБП: +7 9XX XXX-XX-XX\n"
                "Банк: …\n"
                "Получатель: ФИО\n"
                "Комментарий к переводу — номер заявки"
            ),
        },
        {
            "title": "Карта",
            "body": (
                "Банк: Тинькофф\n"
                "Номер карты: XXXX XXXX XXXX XXXX\n"
                "Получатель: ФИО"
            ),
        },
    ]


def ensure_manager_templates(store: MemoryStore, manager_id: int) -> list[dict]:
    key = str(manager_id)
    rows = store.manager_requisites_templates.get(key)
    if rows:
        return list(rows)
    seeded: list[dict] = []
    now = utc_now_iso()
    for item in _builtin_defaults():
        seeded.append(
            {
                "id": uuid4().hex[:12],
                "title": item["title"][:80],
                "body": item["body"][:2000],
                "updated_at": now,
            }
        )
    store.manager_requisites_templates[key] = seeded
    store.save()
    return seeded


def list_templates(store: MemoryStore, manager_id: int) -> list[dict]:
    return ensure_manager_templates(store, manager_id)


def upsert_template(
    store: MemoryStore,
    manager_id: int,
    *,
    template_id: str | None,
    title: str,
    body: str,
) -> dict | None:
    ensure_manager_templates(store, manager_id)
    key = str(manager_id)
    rows = store.manager_requisites_templates.setdefault(key, [])
    title = title.strip()[:80]
    body = body.strip()[:2000]
    now = utc_now_iso()
    if template_id:
        for row in rows:
            if row.get("id") == template_id:
                row["title"] = title
                row["body"] = body
                row["updated_at"] = now
                store.save()
                return dict(row)
        return None
    new_row = {
        "id": uuid4().hex[:12],
        "title": title,
        "body": body,
        "updated_at": now,
    }
    rows.append(new_row)
    store.save()
    return new_row


def delete_template(store: MemoryStore, manager_id: int, template_id: str) -> bool:
    key = str(manager_id)
    rows = store.manager_requisites_templates.get(key, [])
    before = len(rows)
    store.manager_requisites_templates[key] = [
        r for r in rows if r.get("id") != template_id
    ]
    if len(store.manager_requisites_templates[key]) < before:
        store.save()
        return True
    return False