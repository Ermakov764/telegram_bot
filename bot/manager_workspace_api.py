"""Persistent personal workspace and private manager–administration conversations."""
from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from bot import manager_panel as panel, storage
from bot.config import settings
from bot.manager_panel_api import manager_user
from bot.staff_registry import staff_ids_for_role
from bot.upload_safety import assert_upload_allowed
from bot.webapp_auth import WebAppUser, dev_admin_from_headers, dev_user_from_headers, is_administration, parse_init_data

router = APIRouter(prefix="/api/manager/workspace")
message_lock = asyncio.Lock()


def administrator_ids() -> set[int]:
    ids = staff_ids_for_role("administrator") | settings.developer_ids()
    if settings.crm_staff_from_db:
        return ids
    raw = (settings.admin_telegram_ids or "").strip()
    if not raw:
        return ids
    return ids | {int(x.strip()) for x in raw.split(",") if x.strip()}


def admin_ids() -> set[int]:
    return administrator_ids() | staff_ids_for_role("superuser")


def workspace(uid: int) -> dict:
    data = storage.store.manager_workspace.setdefault(str(uid), {})
    for key, default in (("preferences", {}), ("reminders", []), ("read", []), ("messages", []), ("issues", [])):
        data.setdefault(key, default)
    return data


def owned(app_id: str, uid: int):
    app = storage.store.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    panel.accessible(storage.store, app, uid)
    return app


async def staff_user(request: Request) -> WebAppUser:
    from bot.webapp_auth import init_data_from_request as _init_data_from_request
    user = dev_admin_from_headers(dict(request.headers)) or dev_user_from_headers(dict(request.headers)) or parse_init_data(_init_data_from_request(request))
    if not user:
        raise HTTPException(401, "Откройте панель через Telegram")
    if not is_administration(user.telegram_id):
        raise HTTPException(403, "Доступ только администрации")
    return user


def notices(uid: int) -> list[dict]:
    st = storage.store
    data = workspace(uid)
    result = []
    for app in st.applications.values():
        if panel.owner(st, app) != uid:
            continue
        state = panel.row_status(st, app, st.order_for_application(app.id))
        title = {"verify": "Проверьте оплату", "review": "Проверьте результат", "payout": "Ожидается выплата", "refund": "Ожидается возврат"}.get(state, "Заявка закреплена за вами")
        event_id = f"{app.id}:{state}:{app.payment_receipt_version}"
        result.append({"id": event_id, "type": "finance" if state in {"verify", "payout", "refund"} else "work", "row": app.id, "title": title, "text": app.topic, "time": app.created_at, "read": event_id in data["read"]})
    now = datetime.now(timezone.utc).timestamp() * 1000
    for reminder in data["reminders"]:
        app = st.applications.get(reminder["row"])
        if reminder["due"] <= now and app and panel.owner(st, app) == uid:
            result.append({**reminder, "type": "work", "title": "Напоминание", "time": datetime.fromtimestamp(reminder["due"] / 1000, timezone.utc).isoformat(), "read": reminder["id"] in data["read"]})
    from bot.manager_handoffs import pending_for

    for handoff in pending_for(st, uid):
        event_id = f"handoff:{handoff['id']}:{handoff.get('version', 1)}"
        first = (handoff.get("items") or [{}])[0]
        result.append(
            {
                "id": event_id,
                "type": "handoff",
                "row": first.get("id") or "",
                "title": "Вам передают задачи",
                "text": f"{handoff.get('from_manager_id')} → {len(handoff.get('items') or [])} объектов. {handoff.get('reason') or ''}",
                "time": handoff.get("created_at") or "",
                "read": event_id in data["read"],
            }
        )
    return result


@router.get("")
async def get_workspace(user: WebAppUser = Depends(manager_user)):
    from bot.manager_handoffs import pending_for

    data = workspace(user.telegram_id)
    st = storage.store
    accessible = {app.id for app in st.applications.values() if panel.owner(st, app) == user.telegram_id}
    return {
        "preferences": data["preferences"],
        "reminders": [r for r in data["reminders"] if r["row"] in accessible],
        "notices": notices(user.telegram_id),
        "handoffs": pending_for(st, user.telegram_id),
        "issues": [i for i in data.get("issues", []) if not i.get("row") or i["row"] in accessible],
        "reconcile": list(data["preferences"].get("reconcile") or []),
        "adminUnread": sum(not m.get("read") and m["sender"] != user.telegram_id for m in data["messages"]),
        "adminAvailable": bool(admin_ids()),
        "canReply": user.telegram_id in admin_ids(),
        "executors": [{"id": str(uid), "name": f"Исполнитель {uid}", "state": "paused" if uid in st.executor_paused else "ready"} for uid in sorted(settings.executor_ids()) if st.get_role(uid) == "executor"],
    }


class PreferenceIn(BaseModel):
    key: str
    value: object


@router.put("/preferences")
async def save_preferences(body: PreferenceIn, user: WebAppUser = Depends(manager_user)):
    import json
    if body.key not in {"pins", "filters", "recent", "theme", "reconcile"}:
        raise HTTPException(422, "Неизвестная настройка")
    if len(json.dumps(body.value, ensure_ascii=False)) > 20000:
        raise HTTPException(413, "Слишком много настроек")
    if body.key == "theme":
        valid = body.value in ("light", "dark", "system")
    elif body.key == "reconcile":
        valid = isinstance(body.value, list) and len(body.value) <= 200 and all(isinstance(x, str) for x in body.value)
    else:
        valid = isinstance(body.value, list) and len(body.value) <= 100
    if not valid:
        raise HTTPException(422, "Некорректная настройка")
    if body.key in {"pins", "recent"}:
        for app_id in body.value:
            if not isinstance(app_id, str):
                raise HTTPException(422, "Некорректный номер")
            owned(app_id, user.telegram_id)
    workspace(user.telegram_id)["preferences"][body.key] = body.value
    storage.store.save()
    return {"ok": True}


class ReadIn(BaseModel):
    ids: list[str] = Field(max_length=1000)


@router.post("/read")
async def mark_read(body: ReadIn, user: WebAppUser = Depends(manager_user)):
    data = workspace(user.telegram_id)
    allowed = {n["id"] for n in notices(user.telegram_id)}
    data["read"] = list(set(data["read"]) | (set(body.ids) & allowed))[-5000:]
    storage.store.save()
    return {"ok": True}


class ReminderIn(BaseModel):
    row: str
    text: str = Field(min_length=1, max_length=200)
    due: int = Field(gt=0)


@router.post("/reminders")
async def create_reminder(body: ReminderIn, user: WebAppUser = Depends(manager_user)):
    owned(body.row, user.telegram_id)
    data = workspace(user.telegram_id)
    if len(data["reminders"]) >= 100:
        raise HTTPException(409, "Сначала удалите старые напоминания")
    item = {**body.model_dump(), "id": uuid4().hex}
    data["reminders"].append(item)
    storage.store.save()
    return item


@router.delete("/reminders/{reminder_id}")
async def delete_reminder(reminder_id: str, user: WebAppUser = Depends(manager_user)):
    data = workspace(user.telegram_id)
    data["reminders"] = [r for r in data["reminders"] if r["id"] != reminder_id]
    storage.store.save()
    return {"ok": True}


class SnoozeIn(BaseModel):
    due: int = Field(gt=0)


@router.put("/reminders/{reminder_id}")
async def snooze_reminder(reminder_id: str, body: SnoozeIn, user: WebAppUser = Depends(manager_user)):
    data = workspace(user.telegram_id)
    item = next((r for r in data["reminders"] if r["id"] == reminder_id), None)
    if not item:
        raise HTTPException(404, "Напоминание не найдено")
    owned(item["row"], user.telegram_id)
    item["due"] = body.due
    data["read"] = [key for key in data["read"] if key != reminder_id]
    storage.store.save()
    return item


def thread_messages(uid: int, viewer: int) -> list:
    return [{**m, "mine": m["sender"] == viewer, "who": "Вы" if m["sender"] == viewer else ("Администрация" if m["sender"] != uid else f"Менеджер {uid}")} for m in workspace(uid)["messages"]]


@router.get("/messages")
async def get_messages(user: WebAppUser = Depends(manager_user)):
    return {"messages": thread_messages(user.telegram_id, user.telegram_id)}


@router.post("/messages/read")
async def read_messages(body: ReadIn, user: WebAppUser = Depends(manager_user)):
    for message in workspace(user.telegram_id)["messages"]:
        if message["id"] in body.ids and message["sender"] != user.telegram_id:
            message["read"] = True
    storage.store.save()
    return {"ok": True}


async def send_message(uid: int, user: WebAppUser, text: str, order: str, key: str, files: list[UploadFile], reply_to: str = ""):
    if not key or len(key) > 100 or len(text) > 4000 or len(files) > 5:
        raise HTTPException(422, "Некорректное сообщение")
    if not text.strip() and not order and not files:
        raise HTTPException(422, "Добавьте текст или вложение")
    if order:
        owned(order, uid)
    buffers = []
    for file in files:
        raw = await file.read(20 * 1024 * 1024 + 1)
        if len(raw) > 20 * 1024 * 1024:
            raise HTTPException(413, "Файл больше 20 МБ")
        name = Path((file.filename or 'file').replace('\\', '/')).name
        assert_upload_allowed(name, file.content_type or "", raw=raw)
        buffers.append((name, raw))
    fingerprint = hashlib.sha256((text + '\0' + order + ('\0' + reply_to if reply_to else '')).encode())
    for name, raw in buffers:
        fingerprint.update(name.encode() + b'\0' + raw)
    async with message_lock:
        data = workspace(uid)
        prior = next((m for m in data["messages"] if m.get("key") == key and m["sender"] == user.telegram_id), None)
        if prior:
            if prior["fingerprint"] != fingerprint.hexdigest():
                raise HTTPException(409, "Ключ отправки уже использован")
            return {"id": prior["id"]}
        if order:
            owned(order, uid)
        if reply_to and not any(message.get("id") == reply_to for message in data["messages"]):
            raise HTTPException(404, "Сообщение для ответа не найдено")
        used = sum(f["size"] for m in data["messages"] for f in m["files"])
        if used + sum(len(raw) for _, raw in buffers) > 500 * 1024 * 1024:
            raise HTTPException(413, "Лимит вложений переписки — 500 МБ")
        directory = storage.DATA_DIR / 'staff-files'
        directory.mkdir(parents=True, exist_ok=True)
        attachments = []
        try:
            for name, raw in buffers:
                file_id = uuid4().hex
                (directory / file_id).write_bytes(raw)
                attachments.append({"id": file_id, "name": name, "size": len(raw)})
            message = {"id": uuid4().hex, "key": key, "fingerprint": fingerprint.hexdigest(), "sender": user.telegram_id, "text": text.strip(), "order": order, "reply_to": reply_to, "files": attachments, "time": storage.utc_now_iso(), "read": False}
            data["messages"].append(message)
            storage.store.save()
        except Exception:
            if 'message' in locals() and message in data["messages"]:
                data["messages"].remove(message)
            for file in attachments:
                (directory / file["id"]).unlink(missing_ok=True)
            raise
    return {"id": message["id"]}


@router.post("/messages")
async def post_message(text: str = Form(""), order: str = Form(""), key: str = Form(...), reply_to: str = Form(""), files: list[UploadFile] = File(default=[]), user: WebAppUser = Depends(manager_user)):
    if not admin_ids():
        raise HTTPException(409, "Администратор ещё не назначен. Обратитесь к владельцу сервиса")
    return await send_message(user.telegram_id, user, text, order, key, files, reply_to)


@router.get("/staff/threads")
async def staff_threads(user: WebAppUser = Depends(staff_user)):
    return {"threads": [{"id": uid, "count": len(data.get("messages", [])), "last": data["messages"][-1]["time"]} for uid, data in storage.store.manager_workspace.items() if data.get("messages")]}


@router.get("/staff/threads/{uid}")
async def staff_thread(uid: int, user: WebAppUser = Depends(staff_user)):
    return {"messages": thread_messages(uid, user.telegram_id)}


@router.post("/staff/threads/{uid}")
async def staff_reply(uid: int, text: str = Form(""), order: str = Form(""), key: str = Form(...), files: list[UploadFile] = File(default=[]), user: WebAppUser = Depends(staff_user)):
    if str(uid) not in storage.store.manager_workspace:
        raise HTTPException(404, "Переписка не найдена")
    return await send_message(uid, user, text, order, key, files)


@router.get("/files/{file_id}")
async def download_file(file_id: str, request: Request):
    from bot.webapp_auth import init_data_from_request as _init_data_from_request
    user = dev_admin_from_headers(dict(request.headers)) or dev_user_from_headers(dict(request.headers)) or parse_init_data(_init_data_from_request(request))
    if not user:
        raise HTTPException(401, "Откройте панель через Telegram")
    from bot.webapp_auth import is_manager
    administrator = user.telegram_id in admin_ids()
    if not administrator and not is_manager(user.telegram_id):
        raise HTTPException(403, "Доступ закрыт")
    for uid, data in storage.store.manager_workspace.items():
        if not administrator and uid != str(user.telegram_id):
            continue
        for message in data.get("messages", []):
            for file in message["files"]:
                if file["id"] == file_id:
                    path = storage.DATA_DIR / 'staff-files' / file_id
                    if not path.is_file():
                        raise HTTPException(404, "Файл отсутствует")
                    return FileResponse(path, filename=file["name"], media_type="application/octet-stream", headers={"Cache-Control": "no-store"})
    raise HTTPException(404, "Файл недоступен")


class IssueIn(BaseModel):
    row: str = ""
    issue_type: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=2000)


class IssueReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/issues")
async def list_issues(user: WebAppUser = Depends(manager_user)):
    data = workspace(user.telegram_id)
    accessible = {app.id for app in storage.store.applications.values() if panel.owner(storage.store, app) == user.telegram_id}
    return {"issues": [i for i in data.get("issues", []) if not i.get("row") or i["row"] in accessible]}


@router.post("/issues")
async def create_issue(body: IssueIn, user: WebAppUser = Depends(manager_user)):
    if body.row:
        owned(body.row, user.telegram_id)
    data = workspace(user.telegram_id)
    issues = data.setdefault("issues", [])
    if len(issues) >= 100:
        raise HTTPException(409, "Слишком много обращений — закройте старые")
    issue = {
        "id": uuid4().hex,
        "title": body.issue_type,
        "row": body.row,
        "state": "Ожидает ответа",
        "messages": [{"who": "Вы", "text": body.text.strip(), "time": storage.utc_now_iso()}],
    }
    issues.append(issue)
    storage.store.save()
    return issue


@router.post("/issues/{issue_id}/messages")
async def reply_issue(issue_id: str, body: IssueReplyIn, user: WebAppUser = Depends(manager_user)):
    data = workspace(user.telegram_id)
    issue = next((i for i in data.get("issues", []) if i["id"] == issue_id), None)
    if not issue:
        raise HTTPException(404, "Обращение не найдено")
    if issue.get("row"):
        owned(issue["row"], user.telegram_id)
    issue.setdefault("messages", []).append(
        {"who": "Вы", "text": body.text.strip(), "time": storage.utc_now_iso()}
    )
    issue["state"] = "Ожидает ответа"
    storage.store.save()
    return issue


@router.get("/transfers")
async def transfer_history(user: WebAppUser = Depends(manager_user)):
    records = []
    for app in storage.store.applications.values():
        for item in app.manager_panel.get("transfers", []):
            if user.telegram_id in (item["from"], item["to"]):
                records.append({**item, "title": app.topic, "row": app.id})
    return {"transfers": sorted(records, key=lambda x: x["time"], reverse=True)}
