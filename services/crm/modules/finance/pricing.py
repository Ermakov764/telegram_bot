"""Admin parameter registry, tariffs and immutable quote snapshots."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from bot.domain_models import utc_now_iso

DEFAULTS: dict[str, Any] = {
    "payment.first_min_percent": 50,
    "payment.min_amount_rub": 500,
    "payment.max_payments": 3,
    "payment.first_due_days": 3,
    "payment.next_due_days": 2,
    "payment.max_extensions": 2,
    "matching.rating_weight": 40,
    "matching.discipline_weight": 30,
    "matching.capacity_weight": 20,
    "matching.recency_weight": 10,
    "matching.day_timeout_minutes": 20,
    "matching.night_timeout_minutes": 60,
    "matching.miss_pause_after": 3,
    "matching.pause_days": 14,
    "sla.quote_minutes": 10,
    "sla.payment_minutes": 20,
    "sla.review_minutes": 120,
    "sla.matching_minutes": 120,
    "sla.second_manager_minutes": 10,
    "sla.admin_minutes": 5,
    "sla.superuser_minutes": 15,
    "files.retention_days": 90,
}

DEFAULT_TARIFFS = [
    {"code": "lab", "name": "Лабораторная", "price": 1500},
    {"code": "practice", "name": "Практика", "price": 2000},
    {"code": "coursework", "name": "Курсовая", "price": 5000},
    {"code": "thesis_higher", "name": "Диплом ВО", "price": 15000},
    {"code": "thesis_spo", "name": "Диплом СПО", "price": 12000},
    {"code": "article_rinc", "name": "Статья РИНЦ", "price": 6000},
    {"code": "article_vak1", "name": "Статья ВАК-1", "price": 12000},
    {"code": "article_vak2", "name": "Статья ВАК-2", "price": 9000},
    {"code": "article_vak3", "name": "Статья ВАК-3", "price": 7000},
    {"code": "formatting", "name": "Оформление", "price": 800, "page_price_rub": 20},
]

DEFINITIONS = {
    "payment.first_min_percent": ("Первый платёж, %", "payment", "int", 1, 100),
    "payment.min_amount_rub": ("Минимальный платёж, ₽", "payment", "int", 1, 1_000_000),
    "payment.max_payments": ("Максимум платежей", "payment", "int", 1, 30),
    "payment.first_due_days": ("Срок первого платежа, дней", "payment", "int", 1, 30),
    "payment.next_due_days": ("Срок следующих платежей, дней", "payment", "int", 1, 30),
    "payment.max_extensions": ("Продлений на платёж", "payment", "int", 0, 10),
    "matching.day_timeout_minutes": ("Ответ исполнителя днём, мин", "matching", "int", 1, 240),
    "matching.night_timeout_minutes": ("Ответ исполнителя ночью, мин", "matching", "int", 1, 240),
    "matching.miss_pause_after": ("Пропусков до паузы", "matching", "int", 1, 20),
    "matching.pause_days": ("Длительность паузы, дней", "matching", "int", 1, 60),
    "matching.rating_weight": ("Вес рейтинга, %", "matching", "int", 0, 100),
    "matching.discipline_weight": ("Вес дисциплины, %", "matching", "int", 0, 100),
    "matching.capacity_weight": ("Вес загрузки, %", "matching", "int", 0, 100),
    "matching.recency_weight": ("Вес давности назначения, %", "matching", "int", 0, 100),
    "sla.quote_minutes": ("SLA цены, мин", "sla", "int", 1, 1440),
    "sla.payment_minutes": ("SLA проверки платежа, мин", "sla", "int", 1, 1440),
    "sla.review_minutes": ("SLA проверки работы, мин", "sla", "int", 1, 2880),
    "sla.matching_minutes": ("SLA поиска исполнителя, мин", "sla", "int", 1, 2880),
    "sla.second_manager_minutes": ("Эскалация второму менеджеру, мин", "sla", "int", 1, 1440),
    "sla.admin_minutes": ("Эскалация администратору, мин", "sla", "int", 1, 1440),
    "sla.superuser_minutes": ("Эскалация суперпользователю, мин", "sla", "int", 1, 2880),
    "files.retention_days": ("Срок хранения файлов, дней", "files", "int", 1, 3650),
}


def parameters(store: Any) -> dict[str, Any]:
    settings = getattr(store, "admin_settings", {}) or {}
    configured = settings.get("parameters") if isinstance(settings, dict) else {}
    return {**DEFAULTS, **(configured or {})}


def param(store: Any, key: str, default: Any = None) -> Any:
    return parameters(store).get(key, DEFAULTS.get(key, default))


def registry(store: Any) -> dict[str, Any]:
    current = parameters(store)
    entries = []
    for key, (label, group, value_type, minimum, maximum) in DEFINITIONS.items():
        entries.append(
            {
                "key": key,
                "label": label,
                "group": group,
                "type": value_type,
                "minimum": minimum,
                "maximum": maximum,
                "value": current.get(key, DEFAULTS[key]),
                "default": DEFAULTS[key],
            }
        )
    return {
        "version": int((getattr(store, "admin_settings", {}) or {}).get("_version", 0) or 0),
        "parameters": entries,
        "tariffs": list(tariffs(store)),
    }


def validate_value(key: str, value: Any) -> Any:
    definition = DEFINITIONS.get(key)
    if not definition:
        raise ValueError("Неизвестный параметр")
    _label, _group, value_type, minimum, maximum = definition
    if value_type == "int":
        if isinstance(value, bool):
            raise ValueError("Ожидается целое число")
        number = int(value)
        if number < minimum or number > maximum:
            raise ValueError(f"Допустимый диапазон: {minimum}…{maximum}")
        return number
    if value_type == "bool":
        return bool(value)
    return str(value)


def update_parameters(
    store: Any,
    values: dict[str, Any],
    *,
    actor_id: int | str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    settings = dict(getattr(store, "admin_settings", {}) or {})
    current = dict(settings.get("parameters") or {})
    before = dict(current)
    for key, value in values.items():
        if key not in DEFINITIONS:
            raise ValueError(f"Неизвестный параметр: {key}")
        current[key] = validate_value(key, value)
    settings["parameters"] = current
    settings["_version"] = int(settings.get("_version") or 0) + 1
    store.admin_settings = settings
    snapshot = {
        "id": uuid4().hex,
        "version": settings["_version"],
        "at": utc_now_iso(),
        "actor_id": "" if actor_id is None else str(actor_id),
        "reason": str(reason or "")[:500],
        "before": before,
        "after": dict(current),
    }
    versions = getattr(store, "settings_versions", None)
    if versions is None:
        versions = []
        setattr(store, "settings_versions", versions)
    versions.append(snapshot)
    return snapshot



def tariffs(store: Any) -> list[dict[str, Any]]:
    app_settings = getattr(store, "admin_settings", {}) or {}
    rows = app_settings.get("tariffs") if isinstance(app_settings, dict) else None
    if isinstance(rows, dict):
        return [dict(value, code=key) for key, value in rows.items() if isinstance(value, dict)]
    configured = [dict(row) for row in (rows or []) if isinstance(row, dict)]
    return configured or [dict(row) for row in DEFAULT_TARIFFS]


def tariff_for(store: Any, code: str) -> dict[str, Any] | None:
    target = (code or "").strip().lower()
    if not target:
        return None
    for row in tariffs(store):
        if str(row.get("code") or "").strip().lower() == target:
            return row
    for row in tariffs(store):
        if str(row.get("name") or "").strip().lower() == target:
            return row
    return None


def quote_from_tariff(store: Any, work_type_code: str, *, complexity: str = "", pages: int = 0) -> dict[str, Any] | None:
    row = tariff_for(store, work_type_code)
    if not row:
        return None
    result = dict(row)
    try:
        base = int(row.get("price") or row.get("base_price_rub") or 0)
    except (TypeError, ValueError):
        base = 0
    if base <= 0:
        return None
    complexity_extra = {"простая": 0, "средняя": 10, "сложная": 25}.get(str(complexity).lower(), 0)
    page_price = int(row.get("page_price_rub") or 0)
    total = base + round(base * complexity_extra / 100) + page_price * max(0, int(pages or 0))
    result.update(
        {
            "code": row.get("code") or work_type_code,
            "base_price_rub": base,
            "price_rub": total,
            "complexity_percent": complexity_extra,
            "page_price_rub": page_price,
            "pages": max(0, int(pages or 0)),
            "settings_version": int((getattr(store, "admin_settings", {}) or {}).get("_version", 0) or 0),
        }
    )
    return result


def quote_snapshot(
    store: Any,
    *,
    price_rub: int,
    executor_fee_kopecks: int,
    tariff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "price_rub": int(price_rub),
        "executor_fee_kopecks": int(executor_fee_kopecks),
        "settings_version": int((getattr(store, "admin_settings", {}) or {}).get("_version", 0) or 0),
        "tariff": dict(tariff or {}),
        "snapshot_at": utc_now_iso(),
    }

