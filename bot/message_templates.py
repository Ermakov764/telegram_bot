"""Быстрые фразы менеджера в чате (per manager)."""

from __future__ import annotations

from uuid import uuid4

from bot.storage import MemoryStore, utc_now_iso

_BUILTIN_MESSAGE_TEMPLATES = [
    {
        "title": "Принято",
        "body": "Принято, уточню детали и вернусь с ответом.",
    },
    {
        "title": "Уточнить срок",
        "body": "Уточните, пожалуйста, срок сдачи и объём работ.",
    },
    {
        "title": "Плохой чек",
        "body": "Чек не читается — пришлите скриншот или PDF заново.",
    },
    {
        "title": "Нет оплаты",
        "body": "Оплату пока не видим, проверьте реквизиты или пришлите чек снова.",
    },
]

_EXECUTOR_MESSAGE_TEMPLATES = [
    {"title": "Подтвердить срок", "body": "Подтвердите, пожалуйста, срок выполнения заказа."},
    {"title": "Как продвигается?", "body": "Здравствуйте! Подскажите, как продвигается работа?"},
    {"title": "Промежуточная версия", "body": "Пришлите, пожалуйста, промежуточную версию работы."},
    {"title": "Нужна доработка", "body": "Пожалуйста, внесите изменения по замечаниям и пришлите новую версию."},
]


def ensure_manager_message_templates(store: MemoryStore, manager_id: int) -> list[dict]:
    key = str(manager_id)
    rows = store.manager_message_templates.get(key)
    if rows:
        return list(rows)
    seeded: list[dict] = []
    now = utc_now_iso()
    defaults = _EXECUTOR_MESSAGE_TEMPLATES if key.endswith(":executor") else _BUILTIN_MESSAGE_TEMPLATES
    for item in defaults:
        seeded.append(
            {
                "id": uuid4().hex[:12],
                "title": item["title"][:40],
                "body": item["body"][:4000],
                "updated_at": now,
            }
        )
    store.manager_message_templates[key] = seeded
    store.save()
    return seeded


def list_message_templates(store: MemoryStore, manager_id: int) -> list[dict]:
    return ensure_manager_message_templates(store, manager_id)


def upsert_message_template(
    store: MemoryStore,
    manager_id: int,
    *,
    template_id: str | None,
    title: str,
    body: str,
) -> dict | None:
    ensure_manager_message_templates(store, manager_id)
    key = str(manager_id)
    rows = store.manager_message_templates.setdefault(key, [])
    title = title.strip()[:40]
    body = body.strip()[:4000]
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


def reorder_message_templates(
    store: MemoryStore, manager_id: int, template_ids: list[str]
) -> list[dict]:
    ensure_manager_message_templates(store, manager_id)
    key = str(manager_id)
    rows = store.manager_message_templates.setdefault(key, [])
    by_id = {r.get("id"): r for r in rows if r.get("id")}
    ordered: list[dict] = []
    seen: set[str] = set()
    for tid in template_ids:
        tid = str(tid).strip()
        if not tid or tid in seen or tid not in by_id:
            continue
        seen.add(tid)
        ordered.append(by_id[tid])
    for row in rows:
        rid = row.get("id")
        if rid and rid not in seen:
            ordered.append(row)
    store.manager_message_templates[key] = ordered
    store.save()
    return ordered


def delete_message_template(
    store: MemoryStore, manager_id: int, template_id: str
) -> bool:
    key = str(manager_id)
    rows = store.manager_message_templates.get(key, [])
    before = len(rows)
    store.manager_message_templates[key] = [
        r for r in rows if r.get("id") != template_id
    ]
    if len(store.manager_message_templates[key]) < before:
        store.save()
        return True
    return False
