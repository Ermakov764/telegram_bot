"""Organization-wide chat macros (admin-maintained)."""

from __future__ import annotations

from uuid import uuid4

from bot.storage import MemoryStore, utc_now_iso


def list_global_macros(store: MemoryStore, role: str | None = None) -> list[dict]:
    rows = list(store.admin_global_macros or [])
    if role in ("customer", "executor"):
        rows = [r for r in rows if r.get("role") == role]
    return rows


def upsert_global_macro(
    store: MemoryStore,
    *,
    macro_id: str | None,
    title: str,
    body: str,
    role: str,
) -> dict | None:
    if role not in ("customer", "executor"):
        raise ValueError("role")
    title = title.strip()[:80]
    body = body.strip()[:4000]
    now = utc_now_iso()
    rows = store.admin_global_macros
    if macro_id:
        for row in rows:
            if row.get("id") == macro_id:
                row["title"] = title
                row["body"] = body
                row["role"] = role
                row["updated_at"] = now
                store.save()
                return dict(row)
        return None
    new_row = {
        "id": uuid4().hex[:12],
        "title": title,
        "body": body,
        "role": role,
        "updated_at": now,
    }
    rows.append(new_row)
    store.save()
    return new_row


def delete_global_macro(store: MemoryStore, macro_id: str) -> bool:
    before = len(store.admin_global_macros)
    store.admin_global_macros = [r for r in store.admin_global_macros if r.get("id") != macro_id]
    if len(store.admin_global_macros) < before:
        store.save()
        return True
    return False