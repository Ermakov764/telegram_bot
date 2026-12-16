"""Dispute state transitions, independent of Telegram handlers and HTTP routes."""
from datetime import datetime, timedelta, timezone


def resolve_dispute(st, order, dispute, manager_id: int, decision: str) -> bool:
    if dispute.get("status") != "open":
        return False
    now = datetime.now(timezone.utc)
    if order.review_deadline_at:
        try:
            opened = datetime.fromisoformat(dispute["opened_at"])
            deadline = datetime.fromisoformat(order.review_deadline_at)
            if opened.tzinfo and deadline.tzinfo:
                paused = max(timedelta(0), now - opened)
                order.review_deadline_at = (deadline + paused).isoformat()
        except (ValueError, TypeError, KeyError):
            # Older records may lack valid timestamps. Resolve the dispute anyway.
            pass
    dispute.update(
        status="resolved",
        decision=decision[:2000],
        resolved_at=now.isoformat(),
        manager_id=manager_id,
        customer_notice_pending=True,
    )
    st.save()
    return True
