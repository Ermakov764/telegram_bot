"""Administrative workflows separated from HTTP routing."""

from __future__ import annotations
from uuid import uuid4
from bot import global_macros, manager_panel as panel, storage
from bot.manager_workspace_api import workspace
from bot.storage import utc_now_iso
from bot.webapp_auth import WebAppUser
from bot.staff_access import is_owner

from bot.domain_errors import DomainError, ErrorCode
from bot.admin_panel_support import _manager_ids, _manager_unread_for_admin, _admin_notices


async def admin_announce(body, user):
    text = body.text.strip()
    sent = []
    for mid in body.manager_ids:
        if mid not in _manager_ids():
            continue
        data = workspace(mid)
        data.setdefault("messages", []).append(
            {
                "id": uuid4().hex,
                "sender": user.telegram_id,
                "text": f"Рабочее объявление\n{text}",
                "order": "",
                "files": [],
                "read": False,
                "time": utc_now_iso(),
            }
        )
        sent.append(mid)
    storage.store.admin_announcements.append(
        {
            "text": text,
            "to": sent,
            "time": utc_now_iso(),
            "by": user.telegram_id,
        }
    )
    storage.store.save()
    return {"sent": sent}


async def admin_list_macros(user):
    return {"macros": global_macros.list_global_macros(storage.store)}


async def admin_create_macro(body, user):
    row = global_macros.upsert_global_macro(
        storage.store,
        macro_id=None,
        title=body.title,
        body=body.body,
        role=body.role,
    )
    return {"macro": row}


async def admin_update_macro(macro_id, body, user):
    row = global_macros.upsert_global_macro(
        storage.store,
        macro_id=macro_id,
        title=body.title,
        body=body.body,
        role=body.role,
    )
    if not row:
        raise DomainError(ErrorCode.NOT_FOUND, "Макрос не найден")
    return {"macro": row}


async def admin_delete_macro(macro_id, user):
    if not global_macros.delete_global_macro(storage.store, macro_id):
        raise DomainError(ErrorCode.NOT_FOUND, "Макрос не найден")
    return {"ok": True}


async def admin_owner_thread(user):
    rows = []
    for row in storage.store.admin_owner_thread:
        rows.append(
            {
                "id": f"admin:{row.get('time')}:{row.get('issueId') or ''}",
                "sender": "owner" if row.get("who") == "owner" else "administrator",
                "text": row.get("text") or "",
                "time": row.get("time") or "",
                "row": row.get("row") or "",
            }
        )
    rows.sort(key=lambda row: str(row.get("time") or ""))
    return {"messages": rows, "owner": is_owner(user.telegram_id)}


async def admin_send_owner_thread(body, user):
    row = {
        "issueId": f"admin-{uuid4().hex}",
        "who": "administrator",
        "text": body.text.strip(),
        "time": utc_now_iso(),
        "row": body.row,
    }
    storage.store.admin_owner_thread.append(row)
    storage.store.save()
    return {"message": row}


async def admin_notices(unread_only, user):
    notices = _admin_notices(user.telegram_id)
    if unread_only:
        notices = [notice for notice in notices if not notice.get("read")]
    return {
        "notices": notices,
        "unread": sum(1 for notice in notices if not notice.get("read")),
    }


async def admin_notices_read(body, user):
    st = storage.store
    if not hasattr(st, "admin_notice_reads"):
        st.admin_notice_reads = {}
    allowed = {notice["id"] for notice in _admin_notices(user.telegram_id)}
    previous = set((st.admin_notice_reads.get(str(user.telegram_id)) or []))
    st.admin_notice_reads[str(user.telegram_id)] = list((previous | (set(body.ids) & allowed)))[
        -2000:
    ]
    st.save()
    return {
        "ok": True,
        "unread": sum(1 for notice in _admin_notices(user.telegram_id) if not notice.get("read")),
    }


async def admin_journal(limit, user):
    limit = max(1, min(limit, 300))
    entries: list[dict] = []
    for app in storage.store.applications.values():
        for row in app.manager_panel.get("audit", []):
            entries.append(
                {
                    "at": row.get("at") or "",
                    "appId": app.id,
                    "who": str(row.get("manager_id") or ""),
                    "text": row.get("text") or "",
                    "kind": "audit",
                }
            )
        for row in app.manager_panel.get("transfers", []):
            entries.append(
                {
                    "at": row.get("time") or "",
                    "appId": app.id,
                    "who": str(row.get("by_admin") or row.get("to") or ""),
                    "text": f"Передача {row.get('from')} → {row.get('to')}: {row.get('reason') or ''}",
                    "kind": "transfer",
                }
            )
    for row in storage.store.admin_owner_thread:
        entries.append(
            {
                "at": row.get("time") or "",
                "appId": row.get("row") or "",
                "who": row.get("who") or "owner",
                "text": row.get("text") or "",
                "kind": "owner",
            }
        )
    entries.sort(key=lambda x: x.get("at") or "", reverse=True)
    return {"entries": entries[:limit]}


async def admin_external_message(app_id, body, user):
    from bot.manager_panel_commands import message_send

    app = storage.store.applications.get(app_id)
    if not app:
        raise DomainError(ErrorCode.NOT_FOUND, "Заявка не найдена")
    assigned = panel.owner(storage.store, app)
    if not assigned:
        raise DomainError(ErrorCode.CONFLICT, "Сначала назначьте ответственного менеджера")
    proxy = WebAppUser(telegram_id=assigned, username=None)
    text = body.text.strip()
    if not text.lower().startswith("администратор"):
        text = f"[Администратор] {text}"
    await message_send(
        storage.store,
        app,
        proxy,
        {"role": body.role, "text": text},
    )
    panel.audit(
        app,
        user.telegram_id,
        f"Сообщение в чат ({'заказчик' if body.role == 'customer' else 'исполнитель'})",
    )
    storage.store.save()
    return {"ok": True}


async def admin_list_announcements(user):
    return {"announcements": list(reversed(storage.store.admin_announcements[-50:]))}


async def admin_chat_threads(user):
    threads = []
    for mid in _manager_ids():
        data = workspace(mid)
        msgs = data.get("messages", [])
        if not msgs:
            continue
        threads.append(
            {
                "id": str(mid),
                "count": len(msgs),
                "last": msgs[-1]["time"],
                "unread": _manager_unread_for_admin(mid),
            }
        )
    threads.sort(key=lambda x: x["last"], reverse=True)
    return {"threads": threads}


async def admin_chat_thread(manager_id, user):
    if manager_id not in _manager_ids():
        raise DomainError(ErrorCode.NOT_FOUND, "Менеджер не найден")
    from bot.manager_workspace_api import thread_messages

    return {"messages": thread_messages(manager_id, user.telegram_id)}
