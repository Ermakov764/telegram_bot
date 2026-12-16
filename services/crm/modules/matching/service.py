"""Executor filtering, ranking and sequential offer dispatch (Doc 5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from bot.config import settings

COMPLEXITY = {"простая": 1, "средняя": 3, "сложная": 5}
DEFAULT_COMPLEXITY = 3
DEFAULT_CAPACITY = 12
WEIGHTS = {"rating": 0.4, "discipline": 0.3, "capacity": 0.2, "recency": 0.1}


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def order_complexity(order: Any, app: Any | None = None) -> int:
    details = (getattr(app, "work_details", {}) or {}) if app is not None else {}
    value = details.get("complexity") if isinstance(details, dict) else None
    if isinstance(value, (int, float)):
        return max(1, min(5, int(value)))
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered.isdigit():
            return max(1, min(5, int(lowered)))
        for key, units in COMPLEXITY.items():
            if key in lowered:
                return units
    work_type = str(getattr(order, "work_type_code", "") or "")
    if work_type.startswith("thesis") or work_type in {"article_vak1", "article_vak2"}:
        return 5
    return DEFAULT_COMPLEXITY


def executor_meta(store: Any, executor_id: int) -> dict[str, Any]:
    raw = (getattr(store, "admin_executor_meta", {}) or {}).get(str(executor_id)) or {}
    return dict(raw) if isinstance(raw, dict) else {}


def executor_competence(store: Any, executor_id: int) -> int:
    value = executor_meta(store, executor_id).get("competence")
    if value is None or value == "":
        # A configured executor without an explicit competence level is treated
        # as universal; an explicit lower level still filters the candidate.
        return 5
    try:
        return max(1, min(5, int(value)))
    except (TypeError, ValueError):
        return 5


def executor_rating(store: Any, executor_id: int) -> float:
    value = executor_meta(store, executor_id).get("rating")
    try:
        return max(1.0, min(5.0, float(value)))
    except (TypeError, ValueError):
        return 3.0


def executor_disciplines(store: Any, executor_id: int) -> list[str]:
    value = executor_meta(store, executor_id).get("disciplines")
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, list):
        return [str(part).strip() for part in value if str(part).strip()]
    return []


def workload_units(store: Any, executor_id: int) -> int:
    total = 0
    terminal = {"closed", "cancelled", "refund_pending"}
    for order in getattr(store, "orders", {}).values():
        if int(getattr(order, "executor_telegram_id", 0) or 0) != int(executor_id):
            continue
        if getattr(order, "status", "") in terminal:
            continue
        app = getattr(store, "applications", {}).get(getattr(order, "application_id", ""))
        total += order_complexity(order, app)
    return total


def capacity_limit(store: Any, executor_id: int) -> int:
    raw = executor_meta(store, executor_id).get("work_limit")
    try:
        limit = int(raw)
    except (TypeError, ValueError):
        limit = DEFAULT_CAPACITY
    return limit if limit > 0 else DEFAULT_CAPACITY


def free_capacity(store: Any, executor_id: int) -> int:
    return max(0, capacity_limit(store, executor_id) - workload_units(store, executor_id))


def discipline_score(store: Any, executor_id: int, discipline: str) -> float:
    target = (discipline or "").strip().lower()
    if not target:
        return 0.5
    values = [row.lower() for row in executor_disciplines(store, executor_id)]
    if not values:
        return 0.5
    if target in values:
        return 1.0
    settings_map = getattr(store, "admin_settings", {}) or {}
    adjacent = [str(x).lower() for x in ((settings_map.get("discipline_adjacency") or {}).get(target) or [])]
    if any(value in adjacent for value in values):
        return 0.6
    areas = settings_map.get("discipline_areas") or {}
    target_area = str(areas.get(target) or "").lower()
    if target_area and any(str(areas.get(value) or "").lower() == target_area for value in values):
        return 0.3
    return 0.0


def last_assignment_at(store: Any, executor_id: int) -> str:
    rows = [
        getattr(order, "executor_accepted_at", None) or getattr(order, "created_at", "")
        for order in getattr(store, "orders", {}).values()
        if int(getattr(order, "executor_telegram_id", 0) or 0) == int(executor_id)
    ]
    return max((row for row in rows if row), default="")


def recency_score(store: Any, executor_id: int, now: datetime) -> float:
    raw = last_assignment_at(store, executor_id)
    if not raw:
        return 1.0
    try:
        last = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return 1.0
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    days = max(0.0, (now - last.astimezone(timezone.utc)).total_seconds() / 86400)
    return max(0.0, min(1.0, days / 30.0))


def _weight_param(store: Any, key: str, default: int) -> float:
    try:
        from services.crm.modules.finance.pricing import param

        return max(0.0, float(param(store, key, default)))
    except Exception:
        return float(default)


def score_weights(store: Any) -> dict[str, float]:
    raw = {
        "rating": _weight_param(store, "matching.rating_weight", 40),
        "discipline": _weight_param(store, "matching.discipline_weight", 30),
        "capacity": _weight_param(store, "matching.capacity_weight", 20),
        "recency": _weight_param(store, "matching.recency_weight", 10),
    }
    total = sum(raw.values())
    if total <= 0:
        return dict(WEIGHTS)
    return {key: value / total for key, value in raw.items()}


def _meta_ref(store: Any, executor_id: int) -> dict[str, Any]:
    meta_map = getattr(store, "admin_executor_meta", None)
    if meta_map is None:
        meta_map = {}
        setattr(store, "admin_executor_meta", meta_map)
    meta = meta_map.setdefault(str(executor_id), {})
    if not isinstance(meta, dict):
        meta = {}
        meta_map[str(executor_id)] = meta
    return meta


def _int_param(store: Any, key: str, default: int) -> int:
    try:
        from services.crm.modules.finance.pricing import param

        return max(0, int(param(store, key, default)))
    except Exception:
        return default


def offer_stats(store: Any, executor_id: int) -> dict[str, Any]:
    return dict(executor_meta(store, executor_id).get("offer_stats") or {})


def record_offer_response(store: Any, executor_id: int, *, accepted: bool) -> dict[str, Any]:
    from bot.domain_models import utc_now_iso

    meta = _meta_ref(store, executor_id)
    stats = dict(meta.get("offer_stats") or {})
    if accepted:
        stats["accepted"] = int(stats.get("accepted") or 0) + 1
    else:
        stats["rejected"] = int(stats.get("rejected") or 0) + 1
    stats["consecutive_misses"] = 0
    stats["last_response_at"] = utc_now_iso()
    meta["offer_stats"] = stats
    return stats


def record_offer_miss(
    store: Any,
    executor_id: int,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Silence is a miss without a fine; 3 consecutive misses pause offers."""
    from bot.audit import record_audit

    current = _now(now)
    meta = _meta_ref(store, executor_id)
    stats = dict(meta.get("offer_stats") or {})
    stats["misses"] = int(stats.get("misses") or 0) + 1
    stats["consecutive_misses"] = int(stats.get("consecutive_misses") or 0) + 1
    stats["last_miss_at"] = _iso(current)
    meta["offer_stats"] = stats
    threshold = _int_param(store, "matching.miss_pause_after", 3) or 3
    if stats["consecutive_misses"] >= threshold:
        pause_days = _int_param(store, "matching.pause_days", 14) or 14
        paused = set(getattr(store, "executor_paused", []) or [])
        if int(executor_id) not in paused:
            paused.add(int(executor_id))
            setattr(store, "executor_paused", sorted(paused))
            meta["paused_until"] = _iso(current + timedelta(days=pause_days))
            meta["pause_reason"] = f"{threshold} пропуска подряд"
            stats["consecutive_misses"] = 0
            meta["offer_stats"] = stats
            record_audit(
                store,
                action="executor.auto_paused",
                entity_type="executor",
                entity_id=str(executor_id),
                actor_role="system",
                new_value={"paused_until": meta["paused_until"], "reason": meta["pause_reason"]},
                source="matching",
            )
    return stats


def release_expired_pauses(store: Any, *, now: datetime | None = None) -> list[int]:
    current = _now(now)
    released: list[int] = []
    paused = set(getattr(store, "executor_paused", []) or [])
    for executor_id in sorted(paused):
        meta = executor_meta(store, executor_id)
        raw = meta.get("paused_until")
        if not raw:
            continue
        try:
            deadline = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if deadline > current:
            continue
        paused.discard(int(executor_id))
        ref = _meta_ref(store, executor_id)
        ref.pop("paused_until", None)
        ref.pop("pause_reason", None)
        stats = dict(ref.get("offer_stats") or {})
        stats["consecutive_misses"] = 0
        ref["offer_stats"] = stats
        released.append(int(executor_id))
        from bot.audit import record_audit

        record_audit(
            store,
            action="executor.pause_released",
            entity_type="executor",
            entity_id=str(executor_id),
            actor_role="system",
            reason="Автоматическая пауза истекла",
            source="matching",
        )
    if released:
        setattr(store, "executor_paused", sorted(paused))
    return released


def rank_candidates(store: Any, order: Any, *, now: datetime | None = None) -> list[dict[str, Any]]:
    now = _now(now)
    weights = score_weights(store)
    app = getattr(store, "applications", {}).get(getattr(order, "application_id", ""))
    required = order_complexity(order, app)
    discipline = str(getattr(app, "discipline", "") or "") if app is not None else ""
    paused = set(getattr(store, "executor_paused", []) or [])
    previous = set(getattr(order, "previous_executor_ids", []) or [])
    rows: list[dict[str, Any]] = []
    for eid in sorted(settings.executor_ids()):
        if eid in paused or eid in previous:
            continue
        if not settings.allow_self_assignment and int(eid) in {
            int(getattr(order, "customer_telegram_id", 0) or 0),
            int(getattr(order, "manager_telegram_id", 0) or 0),
        }:
            continue
        role = getattr(store, "get_role", lambda _x: None)(eid)
        if role not in {None, "executor"}:
            continue
        competence = executor_competence(store, eid)
        if competence < required:
            continue
        free = free_capacity(store, eid)
        if free < required:
            continue
        rating = executor_rating(store, eid)
        d_score = discipline_score(store, eid, discipline)
        c_score = min(1.0, free / max(1, capacity_limit(store, eid)))
        t_score = recency_score(store, eid, now)
        score = (
            (rating / 5.0) * weights["rating"]
            + d_score * weights["discipline"]
            + c_score * weights["capacity"]
            + t_score * weights["recency"]
        )
        rows.append(
            {
                "executor_id": eid,
                "score": round(score, 4),
                "factors": {
                    "rating": round(rating / 5.0, 4),
                    "discipline": round(d_score, 4),
                    "capacity": round(c_score, 4),
                    "recency": round(t_score, 4),
                },
                "competence": competence,
                "required_complexity": required,
                "free_capacity": free,
            }
        )
    rows.sort(key=lambda row: (-row["score"], -row["factors"]["rating"], row["executor_id"]))
    return rows



def _timeout_param(store: Any, key: str, default: int) -> int:
    try:
        from services.crm.modules.finance.pricing import param

        return max(1, int(param(store, key, default)))
    except Exception:
        return default


def response_timeout_minutes(now: datetime | None = None, store: Any = None) -> int:
    now = _now(now)
    try:
        from zoneinfo import ZoneInfo

        local = now.astimezone(ZoneInfo("Europe/Moscow"))
    except Exception:
        local = now
    day = _timeout_param(store, "matching.day_timeout_minutes", 20)
    night = _timeout_param(store, "matching.night_timeout_minutes", 60)
    return night if 0 <= local.hour < 7 else day


def offer_expiry(now: datetime | None = None, store: Any = None) -> str:
    current = _now(now)
    return _iso(current + timedelta(minutes=response_timeout_minutes(current, store=store)))


def activate_next_offer(store: Any, order_id: str, *, now: datetime | None = None) -> dict[str, Any] | None:
    """Promote the best queued offer to ``pending`` (one executor at a time)."""

    queued = [
        row
        for row in getattr(store, "executor_offers", [])
        if row.get("order_id") == order_id
        and row.get("status") == "queued"
        and not row.get("promoted")
    ]
    if not queued:
        return None
    queued.sort(key=lambda row: (-float(row.get("score") or 0), int(row.get("executor_telegram_id") or 0)))
    offer = queued[0]
    offer["status"] = "pending"
    offer["promoted"] = True
    offer["promoted_at"] = _iso(_now(now))
    offer["expires_at"] = offer_expiry(now, store=store)
    return offer


def expire_pending_offers(store: Any, *, now: datetime | None = None) -> list[dict[str, Any]]:
    current = _now(now)
    changed: list[dict[str, Any]] = []
    for row in list(getattr(store, "executor_offers", [])):
        if row.get("status") != "pending":
            continue
        raw_deadline = row.get("expires_at")
        if not raw_deadline:
            try:
                created = datetime.fromisoformat(str(row.get("created_at")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            raw_deadline = _iso(created + timedelta(minutes=response_timeout_minutes(created, store=store)))
        try:
            deadline = datetime.fromisoformat(str(raw_deadline).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if deadline > current:
            continue
        row["status"] = "expired"
        row["responded_at"] = _iso(current)
        if row.get("executor_telegram_id"):
            record_offer_miss(store, int(row["executor_telegram_id"]), now=current)
        changed.append(row)
        order_id = row.get("order_id")
        if order_id:
            promoted = activate_next_offer(store, str(order_id), now=current)
            if promoted:
                changed.append(promoted)
    return changed

