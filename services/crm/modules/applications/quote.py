"""Pricing and payment schedule setup, shared by all entry points."""
from __future__ import annotations

from typing import Any
from bot.domain_models import ApplicationDraft, utc_now_iso


def set_quoted(
    st,
    app_id: str,
    price_rub: int,
    *,
    payment_requisites: str = "",
    payment_stages: list[dict[str, Any]] | None = None,
    schedule_mode: str = "auto",
    require_acceptance: bool = False,
    quote_snapshot: dict[str, Any] | None = None,
    actor_id: int | None = None,
) -> ApplicationDraft | None:
    from bot.audit import record_audit, record_status_change
    from services.crm.modules.finance.schedule import build_schedule

    app = st.applications.get(app_id)
    if not app:
        return None
    # Legacy callers still pass require_acceptance. Quotes proceed directly to payment.
    old_price = app.price_rub
    old_schedule = [dict(row) for row in (app.payment_schedule or app.payment_stages)]
    app.price_rub = int(price_rub)
    app.schedule_mode = schedule_mode
    if payment_stages is not None:
        schedule = _quoted_work_stages(payment_stages, price_rub)
        if schedule is None:
            return None
        app.payment_schedule = schedule
        app.payment_stages = schedule
    else:
        schedule = build_schedule(app, mode=schedule_mode, store=st)
        if not schedule:
            return None
        app.payment_schedule = schedule
        # Automatic 50/50 and single schedules are payment milestones, not
        # work stages.  Keep the legacy work-stage list empty for them.
        app.payment_stages = []
    app.current_stage = 0
    old_status = app.status
    app.status = "awaiting_payment"
    app.quote_sent_at = None
    app.quote_accepted_at = None
    app.quote_acceptance_required = False
    app.payment_requisites = (payment_requisites or "").strip()[:2000]
    app.quoted_at = utc_now_iso()
    app.quote_snapshot = dict(quote_snapshot or {})
    app.payment_reject_note = None
    st.complete_tasks(app_id, task_types={"quote"})
    record_status_change(
        st, entity_type="application", entity_id=app.id, old_status=old_status,
        new_status=app.status, actor_id=actor_id, actor_role="manager",
        reason="Цена и график платежей зафиксированы", source="manager_panel",
    )
    record_audit(
        st, action="application.quote_created", entity_type="application",
        entity_id=app.id, actor_id=actor_id, actor_role="manager",
        old_value={"price_rub": old_price, "schedule": old_schedule},
        new_value={"price_rub": app.price_rub, "schedule": app.payment_schedule},
        reason="Расчёт цены", source="manager_panel",
    )
    st.save()
    return app



def _quoted_work_stages(payment_stages, price_rub):
    from services.crm.modules.finance.schedule import payment_code

    valid_stages = all(
        isinstance(stage.get("amount_rub"), int)
        and stage["amount_rub"] > 0
        and str(stage.get("description", "")).strip()
        for stage in payment_stages
    )
    if not 2 <= len(payment_stages) <= 30 or not valid_stages:
        return None
    if sum(stage["amount_rub"] for stage in payment_stages) != price_rub:
        return None
    try:
        schedule = []
        keep = (
            "id", "name", "executor_fee_kopecks", "customer_deadline", "executor_deadline",
            "executor_id", "material_package", "spec_version", "committed_description",
            "revision_state", "excluded_executor_ids", "spec_offers", "result_versions",
        )
        for index, stage in enumerate(payment_stages):
            schedule.append({
                **{key: stage[key] for key in keep if key in stage},
                "sequence": index + 1,
                "payment_code": stage.get("payment_code") or payment_code(index + 1),
                "description": str(stage["description"]).strip()[:1000],
                "amount_rub": int(stage["amount_rub"]),
                "confirmed_amount_rub": int(stage.get("confirmed_amount_rub") or (stage["amount_rub"] if stage.get("paid_at") else 0)),
                "credited_rub": int(stage.get("credited_rub") or 0),
                "overpayment_rub": int(stage.get("overpayment_rub") or 0),
                "status": stage.get("status") or ("awaiting_payment" if index == 0 else "pending"),
                "payment_status": stage.get("payment_status") or ("confirmed" if stage.get("paid_at") else "awaiting_payment" if index == 0 else "created"),
                "before_delivery": bool(stage.get("before_delivery", False)),
                "extensions": list(stage.get("extensions") or []),
            })
    except ValueError:
        return None
    return schedule
