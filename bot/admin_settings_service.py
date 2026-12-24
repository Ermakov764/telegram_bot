"""Administrative workflows separated from HTTP routing."""

from __future__ import annotations
import asyncio
from uuid import uuid4
from bot import storage
from bot.config import settings
from bot.storage import utc_now_iso

from bot.domain_errors import DomainError, ErrorCode
from bot.admin_panel_support import _manager_ids, _manager_stats, _all_issues


async def admin_analytics(user):
    managers = [
        {"id": str(mid), "name": f"Менеджер {mid}", **_manager_stats(mid)} for mid in _manager_ids()
    ]
    max_objects = max((m["apps"] + m["orders"] for m in managers), default=1) or 1
    max_tasks = max((m["verify"] + m["review"] + m["payout"] for m in managers), default=1) or 1
    transfer_count = sum(
        len(app.manager_panel.get("transfers", [])) for app in storage.store.applications.values()
    )
    return {
        "managers": managers,
        "maxObjects": max_objects,
        "maxTasks": max_tasks,
        "transferCount": transfer_count,
        "openIssues": sum(issue.get("state") not in {"Решено", "Закрыто"} for issue in _all_issues()),
    }


async def admin_health(user):
    from bot.owner_backup_control import status as infrastructure_status

    infrastructure = infrastructure_status()
    items = [{"name": "CRM Backend", "status": "ok", "detail": "API отвечает"}]
    status_labels = {"healthy": "ok", "unavailable": "error", "degraded": "error", "unknown": "unknown"}
    for item in infrastructure.get("items", []):
        items.append({
            "name": item["name"],
            "status": "unknown" if infrastructure.get("stale") else status_labels.get(item["status"], "unknown"),
            "detail": "Отчёт мониторинга устарел" if infrastructure.get("stale") else item.get("detail", ""),
        })
    if not infrastructure.get("items"):
        items.append({"name": "Мониторинг серверов", "status": "unknown", "detail": "Отчёт мониторинга ещё не получен"})
    files = {"name": "UFS", "status": "disabled", "detail": "Файловый сервис отключён"}
    if settings.ufs_enabled:
        try:
            from bot.ufs_admin_api import _ufs_get

            payload = await asyncio.to_thread(_ufs_get, "/admin/health")
            files = {"name": "UFS", "status": "ok", "detail": str(payload)[:200]}
        except Exception:
            files = {"name": "UFS", "status": "error", "detail": "Файловый сервис недоступен"}
    items.append(files)
    return {"items": items}


async def admin_get_settings(user):
    defaults = {
        "categories": ["Консультация", "Проектная работа", "Разработка", "Аналитика"],
        "reasons": [
            "Не устроила стоимость",
            "Не подошли сроки",
            "Заказчик перестал отвечать",
            "Не найден исполнитель",
            "Заказчик отказался",
            "Другое",
        ],
        "tariffs": [
            {"code": "lab", "name": "Лабораторная", "price": 1500},
            {"code": "practice", "name": "Практика", "price": 2000},
            {"code": "coursework", "name": "Курсовая", "price": 5000, "page_price_rub": 0},
            {"code": "thesis_higher", "name": "Диплом ВО", "price": 15000},
            {"code": "article_rinc", "name": "Статья РИНЦ", "price": 6000},
            {"code": "formatting", "name": "Оформление", "price": 800, "page_price_rub": 20},
        ],
        "threshold": 30,
        "bot_welcome": "Добро пожаловать! Выберите режим работы.",
    }
    stored = dict(storage.store.admin_settings or {})
    version = int(stored.pop("_version", 0) or 0)
    public = {key: value for key, value in stored.items() if not key.startswith("_")}
    audit = list(reversed((getattr(storage.store, "admin_settings_audit", []) or [])[-20:]))
    return {**defaults, **public, "version": version, "audit": audit}


async def admin_put_settings(body, user):
    st = storage.store
    current = dict(st.admin_settings or {})
    version = int(current.get("_version", 0) or 0)
    if body.expected_version is not None and body.expected_version != version:
        raise DomainError(ErrorCode.CONFLICT, "Настройки изменились. Обновите экран перед повтором")
    before = {key: value for key, value in current.items() if not key.startswith("_")}
    payload = {
        "categories": body.categories[:50],
        "reasons": body.reasons[:50],
        "tariffs": body.tariffs[:20],
        "threshold": body.threshold,
        "bot_welcome": body.bot_welcome.strip(),
        "parameters": dict(body.parameters or (current.get("parameters") or {})),
        "_version": version + 1,
    }
    st.admin_settings = payload
    if not hasattr(st, "admin_settings_audit"):
        st.admin_settings_audit = []
    st.admin_settings_audit.append(
        {
            "at": utc_now_iso(),
            "actor_id": str(user.telegram_id),
            "version": version + 1,
            "reason": body.reason.strip(),
            "before": before,
            "after": {
                "categories": payload["categories"],
                "reasons": payload["reasons"],
                "tariffs": payload["tariffs"],
                "threshold": payload["threshold"],
                "bot_welcome": payload["bot_welcome"],
            },
        }
    )
    st.admin_settings_audit = st.admin_settings_audit[-500:]
    versions = getattr(st, "settings_versions", None)
    if versions is None:
        versions = []
        st.settings_versions = versions
    versions.append(
        {
            "id": uuid4().hex,
            "version": version + 1,
            "at": utc_now_iso(),
            "actor_id": str(user.telegram_id),
            "reason": body.reason.strip(),
            "before": before,
            "after": {key: value for key, value in payload.items() if not key.startswith("_")},
        }
    )
    st.settings_versions = versions[-500:]
    st.save()
    return {
        **{key: value for key, value in payload.items() if not key.startswith("_")},
        "version": version + 1,
    }


async def admin_settings_registry(user):
    from bot.pricing import registry

    return registry(storage.store)


async def admin_patch_setting(key, body, user):
    from bot.pricing import update_parameters

    try:
        snapshot = update_parameters(
            storage.store,
            {key: body.value},
            actor_id=user.telegram_id,
            reason=body.reason,
        )
    except ValueError as exc:
        raise DomainError(ErrorCode.VALIDATION_ERROR, str(exc))
    storage.store.save()
    return {"ok": True, "key": key, "snapshot": snapshot}


async def admin_audit(entity_type, entity_id, action, limit, user):
    from bot.audit import audit_rows, verify_audit_chain

    ok, message = verify_audit_chain(storage.store)
    return {
        "rows": audit_rows(
            storage.store,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            limit=limit,
        ),
        "status_history": list(getattr(storage.store, "status_history", [])[-limit:][::-1]),
        "login_view_log": list(getattr(storage.store, "login_view_log", [])[-limit:][::-1]),
        "file_access_logs": list(getattr(storage.store, "file_access_logs", [])[-limit:][::-1]),
        "task_events": list(getattr(storage.store, "task_events", [])[-limit:][::-1]),
        "integrity": {"ok": ok, "message": message},
    }
