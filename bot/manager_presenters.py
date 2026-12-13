"""JSON projections shared by manager-facing HTTP endpoints.

The presenters deliberately depend on an explicit store instance instead of the
global ``bot.storage.store``. HTTP adapters and tests can therefore build the
same card without importing the Mini App monolith.
"""
from __future__ import annotations

from typing import Any

from bot.application_status import application_status_key, application_status_label
from bot.formatting import order_status_label, status_label
from bot.payment_receipt_util import receipt_file_entries, receipt_summary_name
from bot.payment_schedule import schedule_summary
from bot.webapp_files import message_attachment_name
from bot.webapp_inbox import ATTENTION_LABEL, action_hint
from bot.webapp_order_inbox import (
    ORDER_ATTENTION_LABEL,
    order_action_hint,
    order_next_action,
)

TERMINAL_STATUSES = frozenset({"closed", "cancelled"})


def application_item(
    st,
    application,
    *,
    manager_telegram_id: int,
    attention_kind: str | None = None,
    queue_by_app: dict[str, dict] | None = None,
) -> dict[str, Any]:
    """Build a manager application card without HTTP or Telegram concerns."""
    if queue_by_app is not None:
        entry = queue_by_app.get(application.id) or {}
    else:
        entry = st.application_queue_entry(application.id) or {}
    messages = st.client_messages_for_app(application.id)
    last_client_at = (messages[-1].get("at") or "") if messages else ""
    preview = (entry.get("preview") or "").strip()
    if not preview and messages:
        preview = messages[-1]["text"][:80]
    claimed = st.application_claimed_by(application.id)
    can_act, act_tip = st.manager_may_act_on_application(
        application.id, manager_telegram_id
    )
    open_tasks = st.open_tasks_for_entity(application.id)
    receipt = (
        application.payment_receipt
        if isinstance(application.payment_receipt, dict)
        else None
    )
    order = st.order_for_application(application.id)
    order_allowed = bool(
        order and st.manager_may_act_on_order(order.id, manager_telegram_id)[0]
    )
    receipt_entries = receipt_file_entries(receipt) if receipt else []
    return {
        "entity": "application",
        "id": application.id,
        "application_id": application.id,
        "order_id": order.id if order_allowed else None,
        "executor_telegram_id": order.executor_telegram_id if order_allowed else None,
        "id_short": application.id[:8],
        "display_id": application.customer_number or application.id[:8],
        "customer_number": application.customer_number,
        "order_number": getattr(order, "number", "") if order else "",
        "work_type": application.work_type_name,
        "work_type_code": application.work_type_code,
        "topic": application.topic,
        "description": (application.description or "")[:300],
        "status": application.status,
        "status_key": application_status_key(application),
        "status_label": application_status_label(application),
        "needs_awaiting_transfer": (
            application.status == "awaiting_payment"
            and not st.has_open_payment_verify(application.id)
            and bool(application.price_rub)
            and bool((application.payment_requisites or "").strip())
        ),
        "needs_payment_setup": application.status == "awaiting_price"
        or (
            application.status == "awaiting_payment"
            and not st.has_open_payment_verify(application.id)
            and (
                not application.price_rub
                or not (application.payment_requisites or "").strip()
            )
        ),
        "customer_label": (
            f"Заказчик {application.customer_number or '#' + application.id[:8]}"
        ),
        "parts_count": application.parts_count,
        "discipline": application.discipline,
        "customer_deadline_at": application.customer_deadline_at,
        "work_details": application.work_details,
        "client_message_count": len(messages),
        "last_preview": preview or "—",
        "queue_badges": list(entry.get("badges") or []),
        "needs_price": application.status == "awaiting_price",
        "needs_payment_form": (
            application.status == "awaiting_payment"
            and not st.has_open_payment_verify(application.id)
            and not application.payment_stages
        ),
        "needs_payment_verify": st.has_open_payment_verify(application.id),
        "claimed_by": claimed,
        "claimed_by_me": claimed == manager_telegram_id,
        "claimed_by_other": claimed is not None
        and claimed != manager_telegram_id,
        "is_unclaimed": claimed is None,
        "can_claim": claimed is None and bool(open_tasks),
        "can_act": can_act,
        "act_tip": act_tip,
        "created_at": application.created_at or "",
        "customer_telegram_id": application.customer_telegram_id,
        "payment_receipt_name": receipt_summary_name(receipt),
        "payment_receipt_version": application.payment_receipt_version,
        "payment_receipt_primary_name": (
            receipt_entries[0].get("name") if receipt_entries else None
        ),
        "payment_receipt_file_id": (receipt or {}).get("file_id") if receipt else None,
        "payment_receipt_kind": (receipt or {}).get("kind") if receipt else None,
        "payment_receipt_count": len(receipt_entries),
        "payment_receipt_files": [
            {
                "file_id": row["file_id"],
                "kind": row.get("kind", "file"),
                "name": str(row.get("name") or "чек"),
                "content_url": (
                    f"/api/manager/applications/{application.id}"
                    f"/files/{row['file_id']}/content"
                ),
            }
            for row in receipt_entries
        ],
        "price_rub": application.amount_due(),
        "amount_due": application.amount_due(),
        "total_price_rub": application.price_rub,
        "payment_stages": application.payment_stages,
        "payment_schedule": application.payment_schedule,
        "payment_schedule_summary": schedule_summary(application),
        "schedule_mode": application.schedule_mode,
        "quote_status": application.status,
        "quote_sent_at": application.quote_sent_at,
        "quote_accepted_at": application.quote_accepted_at,
        "quote_acceptance_required": application.quote_acceptance_required,
        "quote_snapshot": application.quote_snapshot,
        "current_stage": application.current_stage,
        "payment_requisites": (application.payment_requisites or "").strip() or None,
        "attachments_count": len(application.draft_attachments or []),
        "last_client_at": last_client_at,
        "action_hint": action_hint(
            application, manager_telegram_id=manager_telegram_id, can_act=can_act
        ),
        "attention_kind": attention_kind,
        "attention_label": (
            ATTENTION_LABEL.get(attention_kind or "", "") if attention_kind else ""
        ),
        "can_refuse": can_act
        and application.status in st._MANAGER_MAY_REFUSE_STATUSES
        and application.status not in TERMINAL_STATUSES,
        "can_complete": can_act
        and application.status in st._MANAGER_MAY_COMPLETE_STATUSES
        and application.status not in TERMINAL_STATUSES,
        "refuse_tip": (
            "Отказ — пока заявка ждёт цену или оплату (до начала работы)."
            if application.status not in st._MANAGER_MAY_REFUSE_STATUSES
            else (act_tip or "")
        ),
        "complete_tip": (
            "Завершить можно только после подтверждения оплаты (в работе)."
            if application.status not in st._MANAGER_MAY_COMPLETE_STATUSES
            else (act_tip or "")
        ),
        "payment_reject_history": [
            {
                "at": row.get("at") or "",
                "note": row.get("note") or "",
                "customer_text": row.get("customer_text")
                or row.get("note")
                or "",
            }
            for row in (application.payment_reject_history or [])[-8:]
        ],
    }


def order_item(
    st,
    order,
    *,
    manager_telegram_id: int,
    attention_kind: str | None = None,
) -> dict[str, Any]:
    """Build a manager order card without HTTP or Telegram concerns."""
    entry = st.order_queue_entry(order.id) or {}
    application = st.applications.get(order.application_id)
    messages = st.client_messages_for_app(order.application_id) if application else []
    last_client_at = (messages[-1].get("at") or "") if messages else ""
    preview = (entry.get("preview") or "").strip()
    if not preview and messages:
        preview = messages[-1]["text"][:80]
    claimed = st.order_claimed_by(order.id)
    can_act, act_tip = st.manager_may_act_on_order(order.id, manager_telegram_id)
    next_action, next_label = order_next_action(order, can_act=can_act)
    submissions = st.submissions_for_order(order.id)
    latest = submissions[-1] if submissions else None
    work_file_count = len((latest or {}).get("files") or [])
    work_delivered_count = len(
        {
            index
            for index in (latest or {}).get("customer_delivered_indices", [])
            if isinstance(index, int) and 0 <= index < work_file_count
        }
    )
    work_delivery_label = None
    if order.status == "quality_accepted" and work_delivered_count:
        work_delivery_label = (
            "Файлы переданы заказчику"
            if work_delivered_count == work_file_count
            else "Часть файлов передана заказчику"
        )
    payout = (
        next(
            (
                item
                for item in st.executor_payouts
                if item.get("order_id") == order.id
            ),
            None,
        )
        if can_act
        else None
    )
    return {
        "entity": "order",
        "id": order.id,
        "application_id": order.application_id,
        "id_short": order.id[:8],
        "work_type": order.work_type_name,
        "topic": order.topic,
        "description": (order.description or "")[:300],
        "status": order.status,
        "status_label": work_delivery_label or order_status_label(order.status),
        "customer_label": f"Заказчик · заказ #{order.id[:8]}",
        "parts_count": order.parts_count,
        "payment_stages": application.payment_stages if application else [],
        "current_stage": application.current_stage if application else 0,
        "discipline": application.discipline if application else "",
        "customer_deadline_at": (
            application.customer_deadline_at if application else None
        ),
        "work_details": application.work_details if application else {},
        "client_message_count": len(messages),
        "last_preview": preview or "—",
        "queue_badges": list(entry.get("badges") or []),
        "needs_price": False,
        "needs_payment_verify": False,
        "claimed_by": claimed,
        "claimed_by_me": claimed == manager_telegram_id,
        "claimed_by_other": claimed is not None and claimed != manager_telegram_id,
        "is_unclaimed": False,
        "can_claim": False,
        "can_act": can_act,
        "act_tip": act_tip,
        "created_at": order.created_at or "",
        "customer_telegram_id": order.customer_telegram_id,
        "manager_telegram_id": order.manager_telegram_id,
        "executor_telegram_id": order.executor_telegram_id,
        "payout": (
            {
                "status": payout.get("status"),
                "amount_kopecks": payout.get("amount_kopecks"),
                "requisites": (
                    payout.get("requisites")
                    if payout.get("status") in ("requisites_confirmed", "paid")
                    else None
                ),
                "has_receipt": bool(payout.get("receipt")),
                "receipt_pending": bool(payout.get("receipt_pending")),
                "paid_at": payout.get("paid_at"),
                "draft_version": (payout.get("receipt_draft") or {}).get("version"),
                "has_draft": bool(payout.get("receipt_draft")),
            }
            if payout
            else None
        ),
        "disputes": order.disputes if can_act else [],
        "reassignment_reason": order.reassignment_reason if can_act else "",
        "executor_accepted_at": order.executor_accepted_at,
        "executor_acceptance_unread": bool(
            order.executor_accepted_at and not order.executor_acceptance_seen
        ),
        "executor_unread": sum(
            1
            for message in st.executor_conversation(order.id)
            if message.get("sender") == "executor" and not message.get("manager_read")
        ),
        "executor_last_message_at": (
            st.executor_conversation(order.id)[-1].get("at")
            if st.executor_conversation(order.id)
            else None
        ),
        "deadline_at": order.deadline_at,
        "work_submissions_count": len(submissions),
        "work_file_count": work_file_count,
        "work_delivered_count": work_delivered_count,
        "payment_receipt_name": None,
        "payment_receipt_file_id": None,
        "payment_receipt_kind": None,
        "attachments_count": len(application.draft_attachments or [])
        if application
        else 0,
        "last_client_at": last_client_at,
        "action_hint": order_action_hint(
            order, manager_telegram_id=manager_telegram_id, can_act=can_act
        ),
        "attention_kind": attention_kind,
        "attention_label": (
            ORDER_ATTENTION_LABEL.get(attention_kind or "", "")
            if attention_kind
            else ""
        ),
        "can_refuse": can_act
        and order.status in st._ORDER_MAY_REFUSE_STATUSES
        and order.status not in TERMINAL_STATUSES,
        "can_complete": can_act
        and order.status in st._ORDER_MAY_CLOSE_STATUSES
        and order.status not in TERMINAL_STATUSES,
        "refuse_tip": (
            "Отмена — только пока заказ ждёт исполнителя."
            if order.status not in st._ORDER_MAY_REFUSE_STATUSES
            else (act_tip or "")
        ),
        "complete_tip": (
            "Закрыть можно только после выдачи работы клиенту."
            if order.status not in st._ORDER_MAY_CLOSE_STATUSES
            else (act_tip or "")
        ),
        "order_next_action": next_action,
        "order_next_label": next_label,
        "is_archived": order.status in TERMINAL_STATUSES,
        "archive_outcome": (
            "success"
            if order.status == "closed"
            else ("refused" if order.status == "cancelled" else None)
        ),
    }


def application_item_from_queue(
    st,
    item: dict,
    *,
    manager_telegram_id: int,
    queue_by_app: dict[str, dict] | None = None,
) -> dict[str, Any]:
    application = st.applications.get(item["application_id"])
    if not application:
        return {
            "id": item["application_id"],
            "id_short": item["application_id"][:8],
            "work_type": item.get("work_type", ""),
            "topic": item.get("topic", ""),
            "status": item.get("status", ""),
            "status_label": status_label(item.get("status", "")),
            "last_preview": (item.get("preview") or "—")[:80],
            "queue_badges": list(item.get("badges") or []),
        }
    base = application_item(
        st,
        application,
        manager_telegram_id=manager_telegram_id,
        queue_by_app=queue_by_app,
    )
    if item.get("badges"):
        base["queue_badges"] = list(item["badges"])
    if item.get("preview"):
        base["last_preview"] = item["preview"][:80]
    return base


def is_system_event_message(message: dict) -> bool:
    if message.get("who") != "manager":
        return False
    if message.get("label") == "цена":
        return True
    text = (message.get("text") or "").strip().lower()
    if not text:
        return False
    if message.get("content_kind") == "payment_reject":
        return True
    markers = (
        "оплата подтверждена",
        "оплата не подтверждена",
        "согласована цена",
        "оплату не подтверждена",
        "заявка в работе",
        "заявка закрыта",
    )
    return any(marker in text for marker in markers)


def message_item(
    st,
    message: dict,
    *,
    application_id: str,
) -> dict[str, Any]:
    kind = message.get("content_kind", "text")
    item = {
        "who": message.get("who", "client"),
        "label": message.get("label", ""),
        "text": message.get("text", ""),
        "at": message.get("at", ""),
        "manager_telegram_id": message.get("manager_telegram_id"),
        "content_kind": kind,
        "is_system": is_system_event_message(message),
    }
    file_id = message.get("file_id")
    if file_id:
        application = st.applications.get(application_id)
        item["file_id"] = file_id
        item["file_name"] = message_attachment_name(message, application)
        item["content_url"] = (
            f"/api/manager/applications/{application_id}/files/"
            f"{file_id}/content"
        )
    if message.get("msg_id"):
        item["msg_id"] = message["msg_id"]
    if message.get("reply_to_msg_id"):
        item["reply_to_msg_id"] = message["reply_to_msg_id"]
    if message.get("reply_to"):
        item["reply_to"] = message["reply_to"]
    return item




