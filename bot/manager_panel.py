"""Server projections for the Manager Mini App design.

The application keeps its identity throughout quoting, execution and settlement.
Existing Telegram records remain the source for messages, receipts and submissions.
"""
from __future__ import annotations

from bot.domain_statuses import ApplicationStatus, OrderStatus, TERMINAL_STATUSES

import hashlib
import json
import re
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from bot.staff_access import is_owner
from bot.config import settings
from bot.payment_receipt_util import receipt_file_entries
from bot.payment_schedule import schedule_summary
from bot.storage import ApplicationDraft, MemoryStore, utc_now_iso

MOSCOW = ZoneInfo("Europe/Moscow")
from bot.panel_feed_persist import bump_persisted_sequence, load_feed_state

panel_sequence, panel_epoch = load_feed_state()


def bump_panel_sequence() -> int:
    global panel_sequence
    panel_sequence = bump_persisted_sequence(panel_sequence, panel_epoch)
    return panel_sequence


def local_time(value: str | None) -> str:
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(MOSCOW).strftime("%Y-%m-%dT%H:%M")
    except (ValueError, TypeError):
        return ""


def owner(st: MemoryStore, app: ApplicationDraft) -> int | None:
    order = st.order_for_application(app.id)
    return order.manager_telegram_id if order and order.manager_telegram_id else st.application_claimed_by(app.id)


def accessible(st: MemoryStore, app: ApplicationDraft, manager_id: int, *, claim: bool = False) -> None:
    if is_owner(manager_id):
        return
    assigned = owner(st, app)
    if assigned == manager_id:
        return
    if claim and assigned is None and app.status == ApplicationStatus.AWAITING_PRICE:
        return
    raise HTTPException(403, "Заявка недоступна этому менеджеру")


def revision(st: MemoryStore, app: ApplicationDraft) -> int:
    order = st.order_for_application(app.id)
    payload = {
        "application": asdict(app),
        "order": asdict(order) if order else None,
        "owner": owner(st, app),
        "submissions": st.submissions_for_order(order.id) if order else [],
        "payouts": [p for p in st.executor_payouts if order and p.get("order_id") == order.id],
    }
    payload["application"]["manager_panel"].pop("commands", None)
    payload["application"]["manager_panel"].pop("uploads", None)
    payload["application"]["manager_panel"].pop("upload_usage", None)
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    return int(hashlib.sha256(encoded).hexdigest()[:12], 16)


def _catalog_display_name(item: dict) -> str:
    """Return a filename, not a repeated chat caption.

    Older inbox rows stored the caption ("Чек оплаты: file.pdf") as the only
    available file name. The chat bubble already renders that caption, so the
    attachment card should show just the filename.
    """
    raw = str(item.get("name") or item.get("file_name") or "Файл").strip() or "Файл"
    cleaned = re.sub(
        r"^(?:Чек оплаты|Файл|Вложение):\s*", "", raw, flags=re.IGNORECASE
    ).strip()
    return cleaned or raw


def file_catalog(st: MemoryStore, app: ApplicationDraft) -> dict[str, dict]:
    """Stable opaque IDs for both existing Telegram files and new uploads."""
    catalog = {}

    def add(item, category, key, **extra):
        if not isinstance(item, dict) or not item.get("file_id"):
            return None
        digest = hashlib.sha256(f"{key}:{item['file_id']}".encode()).hexdigest()[:20]
        file_id = f"{app.id}_{digest}"
        # The same Telegram file may be referenced by a message row and by a
        # receipt snapshot. The opaque content key lets the Mini App collapse
        # those references without exposing the Telegram file_id.
        content_key = hashlib.sha256(
            f"{app.id}:{item['file_id']}".encode()
        ).hexdigest()[:20]
        catalog[file_id] = {
            **item, "id": file_id, "category": category,
            "contentKey": content_key,
            "name": _catalog_display_name(item),
            "size": int(item.get("size") or 0), **extra,
        }
        return file_id

    for index, item in enumerate(app.draft_attachments):
        add(item, "material", f"draft:{index}", source="Telegram · заказчик")
    for row in st.manager_inbox:
        if row.get("application_id") != app.id or not row.get("file_id"):
            continue
        financial = row.get("label") == "payment_receipt"
        category = "payment" if financial else "chat" if row.get("type") == "manager_out" else "material"
        add({**row, "kind": row.get("content_kind"), "name": row.get("file_name") or row.get("text") or "Файл"},
            category, f"message:{row.get('msg_id') or row.get('at')}",
            source="Менеджер" if row.get("type") == "manager_out" else "Telegram · заказчик")
    for index, receipt in enumerate(receipt_file_entries(app.payment_receipt)):
        add(receipt, "payment", f"receipt:{app.payment_receipt_version}:{index}")
    for stage_index, stage in enumerate(app.payment_stages):
        for index, receipt in enumerate(receipt_file_entries(stage.get("receipt"))):
            add(receipt, "payment", f"stage-receipt:{stage_index}:{index}", stage=stage_index)
    order = st.order_for_application(app.id)
    if order:
        for submission in st.submissions_for_order(order.id):
            for index, item in enumerate(submission.get("files", [])):
                add(item, "result", f"result:{submission['id']}:{index}",
                    submission_id=submission["id"], index=index, stage=submission.get("stage", 0))
        for row in st.executor_conversation(order.id):
            add(row.get("attachment"), "executor_chat", f"executor-message:{row['id']}")
        for payout in st.executor_payouts:
            if payout.get("order_id") != order.id:
                continue
            for index, item in enumerate(receipt_file_entries(payout.get("receipt"))):
                add(item, "payout", f"payout:{payout['id']}:{index}", payout_id=payout["id"])
    for item in app.manager_panel.get("files", []):
        catalog[item["id"]] = dict(item)
    return catalog


def result_versions(st, order, catalog, stage_index):
    if not order:
        return []
    result = []
    for submission in st.submissions_for_order(order.id):
        if submission.get("stage", 0) != stage_index:
            continue
        review = submission.get("file_reviews", {})
        files = []
        for file_id, item in catalog.items():
            if item.get("submission_id") != submission["id"]:
                continue
            saved = review.get(str(item["index"]), {})
            default = "approved" if submission["status"] == "accepted" else "new"
            files.append({"id": file_id, "state": saved.get("state", default),
                          "note": saved.get("note", ""), "chosen": saved.get("chosen", default == "approved")})
        delivery = submission.get("delivery")
        result.append({
            "id": submission["id"], "number": submission["version"],
            "author": f"Исполнитель {submission['executor_id']}", "time": local_time(submission.get("submitted_at")),
            "note": submission.get("comment", ""), "files": files,
            "state": {"accepted": "approved", "revision": "revision"}.get(submission["status"], "review"),
            "feedback": submission.get("review_comment", ""),
            "issued": bool((delivery or {}).get("completed") or (not delivery and submission.get("customer_delivered_indices"))), "delivery": delivery,
            "deliveryExtras225": submission.get("delivery_extras", []),
        })
    return result


def row_status(st, app, order):
    if app.status in TERMINAL_STATUSES or (order and order.status in TERMINAL_STATUSES):
        return "closed"
    if app.status == ApplicationStatus.AWAITING_PRICE:
        return "quote" if owner(st, app) else "new"
    if app.status == ApplicationStatus.QUOTE_SENT:
        return "wait"
    if app.status == ApplicationStatus.NEEDS_MATERIALS:
        return "wait"
    if app.status == ApplicationStatus.AWAITING_REQUISITES:
        return "agree"
    if app.status == ApplicationStatus.AWAITING_PAYMENT:
        return "verify" if st.has_open_payment_verify(app.id) else "wait"
    if not order:
        return "quote"
    if order.status == OrderStatus.AWAITING_EXECUTOR:
        return "found" if order.executor_telegram_id or order.executor_accepted_at else "assign"
    if order.status == OrderStatus.IN_PROGRESS and order.review_requested_at:
        return "revision"
    if order.status == OrderStatus.IN_PROGRESS and st.submissions_for_order(order.id):
        if st.submissions_for_order(order.id)[-1].get("status") == "revision":
            return "revision"
    return {
        "in_progress": "work", "revision": "revision", "quality_review": "review",
        "quality_accepted": "ready", "delivered": "delivered", "payout_pending": "payout",
        "refund_pending": "refund", "awaiting_stage_payment": "wait",
        "awaiting_final_payment": "wait", "final_payment_verification": "verify",
        "reassignment_pending": "agree",
    }.get(order.status, "work")


def _catalog_id_for_telegram_file(catalog: dict[str, dict], telegram_file_id: str) -> str | None:
    """Choose the richest catalog entry for one physical Telegram file.

    The catalog intentionally contains multiple entries for the same Telegram
    file: a chat message, a payment receipt snapshot, a material, etc. They all
    resolve to the same bytes, so a chat attachment must use only one of them.
    Prefer an entry with a real size and a real filename over the short caption
    row ("Чек оплаты: …"), which historically had no name/size metadata.
    """
    candidates = [
        (file_id, item)
        for file_id, item in catalog.items()
        if item.get("file_id") == telegram_file_id
    ]
    if not candidates:
        return None

    def quality(pair: tuple[str, dict]) -> tuple[int, int, int, int, int]:
        item = pair[1]
        name = str(item.get("name") or "").strip()
        size = int(item.get("size") or 0)
        generic = name.casefold() in {"", "файл", "вложение", "file", "document"}
        caption = name.casefold().startswith(("чек оплаты:", "файл:", "вложение:"))
        return (
            int(size > 0),
            int(not generic),
            int(not caption),
            int(bool(item.get("mime") or item.get("content_kind"))),
            int(item.get("category") == "payment"),
        )

    return max(candidates, key=quality)[0]


def chat_message_rows(st, app, order, catalog: dict[str, dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for role in ("customer", "executor"):
        if role == "customer":
            records = st.conversation_for_application(app.id, limit=150)
            rows_out = []
            for record in records[-150:]:
                item = {
                    "text": record.get("text", ""),
                    "me": record.get("who") == "manager",
                    "time": local_time(record.get("at")),
                    "manager": "Менеджер",
                }
                if record.get("file_id"):
                    file_id = _catalog_id_for_telegram_file(catalog, record["file_id"])
                    if file_id:
                        item["fileIds"] = [file_id]
                    else:
                        item["file"] = record.get("file_name") or "Вложение"
                if record.get("msg_id"):
                    item["msgId"] = record["msg_id"]
                if record.get("reply_to_msg_id"):
                    item["replyToMsgId"] = record["reply_to_msg_id"]
                rows_out.append(item)
            out[role] = rows_out
            continue
        if not order:
            out[role] = []
            continue
        rows_out = []
        records = st.executor_conversation_for(order.id, order.executor_telegram_id) if order.executor_telegram_id else []
        for record in records[-150:]:
            item = {
                "text": record.get("text", ""),
                "me": record.get("sender") == "manager",
                "time": local_time(record.get("at")),
                "manager": "Менеджер",
            }
            attachment = record.get("attachment") or {}
            telegram_id = attachment.get("file_id")
            if telegram_id:
                file_id = _catalog_id_for_telegram_file(catalog, telegram_id)
                if file_id:
                    item["fileIds"] = [file_id]
                else:
                    item["file"] = attachment.get("name") or "Файл"
            if record.get("id"):
                item["msgId"] = record["id"]
            if record.get("reply_to_msg_id"):
                item["replyToMsgId"] = record["reply_to_msg_id"]
            rows_out.append(item)
        out[role] = rows_out
    return out


def _row_receipt_ids(app, catalog: dict[str, dict]) -> list[str]:
    current_receipts = {
        item.get("file_id") for item in receipt_file_entries(app.payment_receipt)
    }
    seen_receipts = set()
    receipt_ids: list[str] = []
    for key, item in catalog.items():
        telegram_id = item.get("file_id")
        if (
            item["category"] == "payment"
            and telegram_id in current_receipts
            and telegram_id not in seen_receipts
        ):
            receipt_ids.append(key)
            seen_receipts.add(telegram_id)
    return receipt_ids


def _row_own_details(
    st,
    app,
    order,
    meta: dict,
    *,
    catalog: dict[str, dict],
    materials: list[dict],
    payouts: list[dict],
    amount_kopecks,
) -> dict:
    return {
        "payout": amount_kopecks // 100 if amount_kopecks is not None else None,
        "executor": (
            f"Исполнитель {order.executor_telegram_id}"
            if order and order.executor_telegram_id
            else None
        ),
        "executorId": order.executor_telegram_id if order else None,
        "conversationId": (
            f"{order.id}:{order.assignment_version}" if order else None
        ),
        "orderStatus": order.status if order else None,
        "executorAcceptanceUnread": bool(
            order
            and order.executor_accepted_at
            and not order.executor_acceptance_seen
        ),
        "executorDeadline": local_time(
            order.deadline_at if order else meta.get("executor_deadline")
        ),
        "files": [
            catalog[item["id"]]["name"]
            for item in materials
            if item["status"] != "deleted"
        ],
        "materialIds": [item["id"] for item in materials],
        "materialSpace": {
            "items": materials,
            "packages": meta.get("packages", []),
            "shareUrl": settings.webapp_public_url.rstrip("/")
            + "/materials/"
            + meta["share_token"]
            if meta.get("share_token")
            else "",
        },
        "approvedMaterialPackage": meta.get(
            "package", {"version": 1, "files": []}
        ),
        "events": [event["text"] for event in meta.get("audit", [])],
        "requisites": app.payment_requisites,
        "paymentComment": meta.get("payment_comment", ""),
        "displayId": getattr(order, "number", "")
        or app.customer_number
        or app.id[:8],
        "customerNumber": app.customer_number,
        "orderNumber": getattr(order, "number", "") if order else "",
        "quoteStatus": app.status,
        "quoteSentAt": app.quote_sent_at,
        "quoteAcceptedAt": app.quote_accepted_at,
        "quoteAcceptanceRequired": app.quote_acceptance_required,
        "paymentSchedule": schedule_summary(app),
        "receiptVersion": app.payment_receipt_version,
        "receiptIds": [],
        "resultVersions224": result_versions(st, order, catalog, 0),
        "refund": order.refund if order else None,
        "disputes": order.disputes if order else [],
        "cancelRequest": order.cancel_request if order else None,
        "payouts": payouts,
        "eligibleCount": sum(
            1
            for offer in st.executor_offers
            if order
            and offer.get("order_id") == order.id
            and offer.get("status") == "pending"
        ),
    }



def _stage_projection(
    st,
    app,
    order,
    meta: dict,
    *,
    index: int,
    stage: dict,
    payout: dict | None,
    catalog: dict[str, dict],
    base: dict,
) -> dict:
    return {
        "id": stage.get("id", f"{app.id}-{index}"),
        "name": stage.get("name", f"Этап {index + 1}"),
        "result": (
            stage["description"]
            if stage.get("revision_state") != "pending"
            else stage.get("committed_description", stage["description"])
        ),
        "price": stage["amount_rub"],
        "pendingSpec": stage.get("pending_spec_description")
        if stage.get("revision_state") == "pending"
        else None,
        "fee": stage.get("executor_fee_kopecks", stage["amount_rub"] * 30) // 100,
        "execDue": local_time(
            stage.get("executor_deadline")
            or (order.deadline_at if order else meta.get("executor_deadline"))
        ),
        "clientDue": local_time(
            stage.get("customer_deadline") or app.customer_deadline_at
        ),
        "paid": bool(stage.get("paid_at")),
        "accepted": stage.get("status") == "accepted",
        "paidOut": bool(payout and payout.get("status") == "paid"),
        "payoutId": payout["id"] if payout else None,
        "issued": bool(
            result_versions(st, order, catalog, index)
            and result_versions(st, order, catalog, index)[-1]["issued"]
        ),
        "assignee": (
            f"Исполнитель {stage.get('executor_id') or order.executor_telegram_id}"
            if order
            and stage.get("revision_state") != "search"
            and (stage.get("executor_id") or order.executor_telegram_id)
            else None
        ),
        "receiptIds": (
            base["receiptIds"]
            if index == app.current_stage
            else [
                key
                for key, item in catalog.items()
                if item["category"] == "payment" and item.get("stage") == index
            ]
        ),
        "payoutFileIds": [
            key
            for key, item in catalog.items()
            if payout and item.get("payout_id") == payout["id"]
        ],
        "specHistory": stage.get("spec_history", []),
        "pendingMaterialPackage": stage.get("pending_material_package"),
        "specVersion": stage.get("spec_version", 1),
        "revisionState": stage.get("revision_state", ""),
        "materialPackage": stage.get("material_package")
        or base["approvedMaterialPackage"],
        "resultVersions224": result_versions(st, order, catalog, index),
    }



def _row_base(st, app, order, assigned, *, own: bool, meta: dict, status: str) -> dict:
    return {
        "id": app.id,
        "requestKey": app.id,
        "displayId": meta.get("number", app.id[:8]),
        "version": revision(st, app),
        "applicationId": app.id,
        "orderId": order.id if order else None,
        "managerId": str(assigned) if assigned else None,
        "owner": own,
        "kind": "order" if order else "app",
        "status": status,
        "title": app.topic or app.work_type_name,
        "workType": app.work_type_name,
        "person": meta.get("customer_name")
        or f"Заказчик {app.customer_telegram_id}",
        "due": local_time(app.customer_deadline_at).replace("T", " "),
        "customerDeadline": local_time(app.customer_deadline_at),
        "createdAt": app.created_at,
        "amount": app.price_rub or 0,
        "amountDue": app.amount_due(),
        "paymentSchedule": schedule_summary(app),
        "desc": app.description if own else "",
        "files": [],
        "events": [],
        "unread": 0,
    }



def _row_payment_stages(
    st,
    app,
    order,
    meta: dict,
    *,
    catalog: dict[str, dict],
    payouts: list[dict],
    base: dict,
) -> dict:
    stages = [
        _stage_projection(
            st,
            app,
            order,
            meta,
            index=index,
            stage=stage,
            payout=next((p for p in payouts if p.get("stage") == index), None),
            catalog=catalog,
            base=base,
        )
        for index, stage in enumerate(app.payment_stages)
    ]
    return {"paymentStages": stages, "stageIndex": app.current_stage}


def row_projection(st, app, manager_id, *, admin_view: bool = False):
    order = st.order_for_application(app.id)
    assigned = owner(st, app)
    own = assigned == manager_id or admin_view or is_owner(manager_id)
    meta = app.manager_panel
    status = row_status(st, app, order)
    base = _row_base(
        st, app, order, assigned, own=own, meta=meta, status=status
    )
    if not own:
        base.update(
            amount=0,
            person="Заказчик",
            desc="",
            files=[],
            events=[],
            materialIds=[],
            receiptIds=[],
            paymentStages=[],
        )
        return base, {}, {}, []
    catalog = file_catalog(st, app)
    material_reviews = meta.get("materials", {})
    materials = [
        {
            "id": file_id,
            "status": "new",
            "selected": False,
            "stage": "all",
            "source": item.get("source", "Менеджер"),
            "time": local_time(item.get("at")),
            "comment": item.get("comment", ""),
            "internal": "",
            "executorNote": "",
            **material_reviews.get(file_id, {}),
        }
        for file_id, item in catalog.items()
        if item["category"] == "material"
    ]
    payouts = [
        p for p in st.executor_payouts if order and p.get("order_id") == order.id
    ]
    amount_kopecks = (
        order.executor_payout_kopecks if order else meta.get("executor_fee_kopecks")
    )
    base.update(
        _row_own_details(
            st,
            app,
            order,
            meta,
            catalog=catalog,
            materials=materials,
            payouts=payouts,
            amount_kopecks=amount_kopecks,
        )
    )
    from bot.sla import sla_payload

    base["sla"] = sla_payload(st, "application", app.id) + (
        sla_payload(st, "order", order.id) if order else []
    )
    base["receiptIds"] = _row_receipt_ids(app, catalog)
    if app.payment_stages:
        base.update(
            _row_payment_stages(
                st,
                app,
                order,
                meta,
                catalog=catalog,
                payouts=payouts,
                base=base,
            )
        )
    messages = chat_message_rows(st, app, order, catalog)
    return base, catalog, messages, meta.get("notes", [])


def _unread_counts(st: MemoryStore, app, manager_id: int, assigned: int | None) -> tuple[int, int, int]:
    order = st.order_for_application(app.id)
    read_at = app.manager_panel.get("read_at", {}).get(str(manager_id), {}).get("customer", "")
    customer_unread = (
        sum(1 for message in st.client_messages_for_app(app.id) if message.get("at", "") > read_at)
        if assigned == manager_id
        else 0
    )
    executor_unread = (
        sum(
            1
            for message in st.executor_conversation_for(order.id, order.executor_telegram_id)
            if message.get("sender") == "executor" and not message.get("manager_read")
        )
        if order and order.executor_telegram_id and assigned == manager_id
        else 0
    )
    unread_bucket = app.manager_panel.get("unread", {}).get(str(manager_id))
    if isinstance(unread_bucket, bool) and unread_bucket:
        customer_unread = max(1, customer_unread)
    elif isinstance(unread_bucket, dict):
        if unread_bucket.get("customer"):
            customer_unread = max(1, customer_unread)
        if unread_bucket.get("executor"):
            executor_unread = max(1, executor_unread)
    return customer_unread, executor_unread, customer_unread + executor_unread


def row_lite(st: MemoryStore, app, manager_id: int):
    """Lightweight list card without catalog/messages (CRM-07)."""
    order = st.order_for_application(app.id)
    assigned = owner(st, app)
    own = assigned == manager_id or is_owner(manager_id)
    meta = app.manager_panel
    status = row_status(st, app, order)
    base = {
        "id": app.id,
        "requestKey": app.id,
        "displayId": getattr(order, "number", "") or app.customer_number or meta.get("number", app.id[:8]),
        "version": revision(st, app),
        "applicationId": app.id,
        "orderId": order.id if order else None,
        "managerId": str(assigned) if assigned else None,
        "owner": own,
        "kind": "order" if order else "app",
        "status": status,
        "title": app.topic or app.work_type_name,
        "workType": app.work_type_name,
        "person": meta.get("customer_name") or f"Заказчик {app.customer_telegram_id}",
        "due": local_time(app.customer_deadline_at).replace("T", " "),
        "customerDeadline": local_time(app.customer_deadline_at),
        "createdAt": app.created_at,
        "amount": app.price_rub or 0 if own else 0,
        "amountDue": app.amount_due() if own else 0,
        "paymentSchedule": schedule_summary(app) if own else [],
        "desc": app.description if own else "",
        "files": [],
        "events": [],
        "unread": 0,
    }
    if not own:
        return base, {}, {}, []
    base.update(
        {
            "conversationId": f"{order.id}:{order.assignment_version}" if order else None,
            "orderStatus": order.status if order else None,
            "receiptVersion": app.payment_receipt_version,
            "stageIndex": app.current_stage,
            "paymentStages": [
                {
                    "id": stage.get("id", f"{app.id}-{index}"),
                    "name": stage.get("name", f"Этап {index + 1}"),
                    "paid": bool(stage.get("paid_at")),
                }
                for index, stage in enumerate(app.payment_stages)
            ]
            if app.payment_stages
            else [],
        }
    )
    return base, {}, {}, []


def conversation_bundle(
    st: MemoryStore,
    app,
    manager_id: int,
    role: str,
    *,
    after: str = "",
    limit: int = 80,
) -> dict:
    require_role = role in ("customer", "executor")
    if not require_role:
        raise HTTPException(422, "Укажите собеседника")
    order = st.order_for_application(app.id)
    conversation_id = f"{order.id}:{order.assignment_version}" if order else None
    catalog = file_catalog(st, app)
    messages = chat_message_rows(st, app, order, catalog).get(role, [])
    limit = max(1, min(limit, 150))
    resync = False
    if after:
        ids = [row.get("msgId") for row in messages if row.get("msgId")]
        if after not in ids:
            resync = True
            chunk = messages[-limit:]
        else:
            index = ids.index(after)
            chunk = messages[index + 1 : index + 1 + limit]
    else:
        chunk = messages[-limit:]
    cursor = messages[-1].get("msgId", "") if messages else ""
    return {
        "appId": app.id,
        "role": role,
        "conversationId": conversation_id,
        "messages": chunk,
        "cursor": cursor,
        "resync": resync,
        "key": f"{app.id}|{role}",
    }


def request_detail(st: MemoryStore, app_id: str, manager_id: int) -> dict:
    app = st.applications.get(app_id)
    if not app:
        raise HTTPException(404, "Заявка не найдена")
    assigned = owner(st, app)
    if not is_owner(manager_id) and assigned != manager_id and not (assigned is None and app.status == ApplicationStatus.AWAITING_PRICE):
        raise HTTPException(403, "Заявка недоступна этому менеджеру")
    row, files, messages, notes = row_projection(st, app, manager_id)
    customer_unread, executor_unread, total_unread = _unread_counts(st, app, manager_id, assigned)
    row["unread"] = total_unread
    bundle = {
        "row": row,
        "files": {key: {k: v for k, v in item.items() if k != "file_id"} for key, item in files.items()},
        "messages": {f"{app.id}|{role}": records for role, records in messages.items()},
        "notes": {app.id: notes},
        "unreadByRole": {app.id: {"customer": customer_unread, "executor": executor_unread}},
    }
    if (assigned == manager_id or is_owner(manager_id)) and app.manager_panel.get("quote_draft"):
        bundle["quoteDraft"] = app.manager_panel["quote_draft"]
    return bundle


def _hydrate_app_bundle(result: dict, st: MemoryStore, app, manager_id: int) -> None:
    _, files, messages, notes = row_projection(st, app, manager_id)
    result["files"].update(
        {key: {k: v for k, v in item.items() if k != "file_id"} for key, item in files.items()}
    )
    result["notes"][app.id] = notes
    for role, records in messages.items():
        result["messages"][f"{app.id}|{role}"] = records
    for item in result["rows"]:
        if item.get("id") == app.id:
            item.pop("_lite", None)
            break
    if owner(st, app) == manager_id and app.manager_panel.get("quote_draft"):
        result["quoteDrafts"][app.id] = app.manager_panel["quote_draft"]


def bootstrap(
    st: MemoryStore,
    manager_id: int,
    *,
    lite: bool = True,
    hydrate_app_id: str | None = None,
) -> dict:
    result = {
        "manager": {"id": str(manager_id), "name": str(manager_id)},
        "sequence": panel_sequence,
        "epoch": panel_epoch,
        "lite": lite,
        "managers": [{"id": str(uid), "name": f"Менеджер {uid}"} for uid in sorted(settings.manager_ids())],
        "rows": [],
        "messages": {},
        "unreadByRole": {},
        "notes": {},
        "files": {},
        "quoteDrafts": {},
        "closeReasons": st.admin_settings.get("reasons") or [],
        "tariffs": list((st.admin_settings or {}).get("tariffs") or []),
        "parameters": dict((st.admin_settings or {}).get("parameters") or {}),
        "settingsVersion": int((st.admin_settings or {}).get("_version", 0) or 0),
    }
    for app in sorted(st.applications.values(), key=lambda value: value.created_at, reverse=True):
        assigned = owner(st, app)
        if not is_owner(manager_id) and assigned != manager_id and not (assigned is None and app.status == ApplicationStatus.AWAITING_PRICE):
            continue
        if lite:
            row, files, messages, notes = row_lite(st, app, manager_id)
            row["_lite"] = True
        else:
            row, files, messages, notes = row_projection(st, app, manager_id)
        customer_unread, executor_unread, total_unread = _unread_counts(st, app, manager_id, assigned)
        row["unread"] = total_unread
        result["rows"].append(row)
        result["unreadByRole"][app.id] = {"customer": customer_unread, "executor": executor_unread}
        if not lite:
            result["files"].update(
                {key: {k: v for k, v in item.items() if k != "file_id"} for key, item in files.items()}
            )
            result["notes"][app.id] = notes
            for role, records in messages.items():
                result["messages"][f"{app.id}|{role}"] = records
        if (assigned == manager_id or is_owner(manager_id)) and app.manager_panel.get("quote_draft"):
            result["quoteDrafts"][app.id] = app.manager_panel["quote_draft"]
    executors = [uid for uid in settings.executor_ids() if st.get_role(uid) == "executor"]
    paused = sum(uid in st.executor_paused for uid in executors)
    result["capacity"] = {"ready": len(executors) - paused, "paused": paused}
    result["requisiteMacros"] = [
        {"id": item["id"], "name": item["title"], "text": item["body"]}
        for item in st.manager_requisites_templates.get(str(manager_id), [])
    ]
    result["maxFileBytes"] = min(settings.customer_max_file_mb, 20) * 1024 * 1024
    if lite and hydrate_app_id:
        hydrate_app = st.applications.get(hydrate_app_id)
        if hydrate_app:
            assigned = owner(st, hydrate_app)
            if assigned == manager_id or is_owner(manager_id) or (
                assigned is None and hydrate_app.status == ApplicationStatus.AWAITING_PRICE
            ):
                _hydrate_app_bundle(result, st, hydrate_app, manager_id)
    return result


def audit(app, manager_id, text):
    app.manager_panel.setdefault("audit", []).append({"id": hashlib.sha256(f"{utc_now_iso()}:{text}".encode()).hexdigest()[:16],
                                                       "at": utc_now_iso(), "manager_id": manager_id, "text": text})
