"""Durable Telegram delivery with short row-locked claims and fenced leases."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import exists, or_, select, update
from sqlalchemy.orm import aliased
from bot.crm_core_models import NotificationDependency, NotificationJob
from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup

from bot import crm_db
from bot.crm_transactions import current_session

TERMINAL_JOB_STATUSES = ("delivered", "cancelled", "dead_letter")
DEPENDENCY_RELEASED_STATUSES = ("delivered", "cancelled", "dead_letter")


def _max_attempts() -> int:
    from bot.config import settings

    return max(1, int(getattr(settings, "notification_max_attempts", 8) or 8))


def enqueue(db, identifier, *, chat_id, text, reply_markup=None, file_id=None, content_kind="document",
            application_id=None, order_id=None, required_role=None, assignment_version=None,
            sensitive=False, file_name=None):
    """Called in the same transaction as the business operation."""
    if db.get(NotificationJob, identifier) is not None:
        return
    payload = {"chat_id": chat_id, "text": text}
    from bot.ufs_file_ref import ufs_version_from_file_id

    if file_id and ufs_version_from_file_id(str(file_id)):
        # UFS-файл нельзя передавать Telegram как file_id: подписанная ссылка
        # строится непосредственно перед отправкой и живёт ограниченное время.
        payload = {
            "chat_id": chat_id,
            "text": text,
            "signed_file_id": str(file_id),
            "signed_app_id": str(application_id) if application_id else None,
            "filename": str(file_name or "файл")[:200],
        }
    elif file_id:
        kind = "photo" if content_kind == "photo" else "document"
        payload = {"chat_id": chat_id, kind: file_id, "caption": text[:1024] or None,
                   "method": "send_" + kind}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup.model_dump(mode="json", exclude_none=True)
    recipient = None
    try:
        recipient = int(chat_id)
    except (TypeError, ValueError):
        recipient = None
    version = None
    try:
        version = int(assignment_version) if assignment_version is not None else None
    except (TypeError, ValueError):
        version = None
    db.add(NotificationJob(
        id=identifier, payload=payload, status="pending", attempts=0,
        available_at=datetime.now(timezone.utc),
        application_id=str(application_id) if application_id else None,
        order_id=str(order_id) if order_id else None,
        recipient_id=recipient,
        required_role=str(required_role).strip().lower() if required_role else None,
        assignment_version=version,
        sensitive=bool(sensitive),
    ))
    db.flush()


def claim_one(*, lease_seconds=120):
    if current_session() is not None:
        raise RuntimeError("Notification delivery requires an independent transaction")
    now = datetime.now(timezone.utc)
    with crm_db.session() as db, db.begin():
        previous = aliased(NotificationJob)
        blocked = exists(select(NotificationDependency.job_id).join(
            previous, previous.id == NotificationDependency.previous_job_id,
        ).where(NotificationDependency.job_id == NotificationJob.id,
                previous.status.notin_(list(DEPENDENCY_RELEASED_STATUSES))))
        from bot.notification_access import job_access_from_columns, validate_job_access

        max_attempts = _max_attempts()
        for _ in range(100):
            job = db.scalar(select(NotificationJob).where(
                ~blocked,
                NotificationJob.status.in_(["pending", "sending"]),
                NotificationJob.available_at <= now,
            ).order_by(NotificationJob.available_at, NotificationJob.id)
              .with_for_update(skip_locked=True).limit(1))
            if job is None:
                return None
            lease_expired = job.status == "sending"
            if job.attempts >= max_attempts:
                job.status = "dead_letter"
                job.lease_token = None
                job.dead_lettered_at = now
                job.error_code = "lease_expired" if lease_expired else "attempts_exhausted"
                job.last_error = f"dead_letter: {job.error_code} after {job.attempts} attempts"[:1000]
                job.outcome_unknown = job.outcome_unknown or lease_expired
                db.flush()
                continue
            if lease_expired:
                job.outcome_unknown = True
            job.status = "sending"
            job.attempts += 1
            job.lease_token = uuid4().hex
            job.available_at = now + timedelta(seconds=lease_seconds)
            access = job_access_from_columns(job)
            if access.needs_check:
                allowed, reason = validate_job_access(db, access)
                if not allowed:
                    job.status = "cancelled"
                    job.lease_token = None
                    job.cancelled_at = now
                    job.error_code = reason[:64]
                    job.last_error = f"cancelled: {reason}"[:1000]
                    db.flush()
                    continue
            payload = dict(job.payload)
            dependency = db.get(NotificationDependency, job.id)
            if dependency:
                previous_job = db.get(NotificationJob, dependency.previous_job_id)
                payload["message_id"] = previous_job.message_id if previous_job else None
            return job.id, job.lease_token, payload, job.attempts
        return None


@dataclass(frozen=True)
class DeliveryFailure:
    code: str
    disposition: str
    message: str = ""
    retry_after: int | None = None


def classify_delivery_error(exc: BaseException) -> DeliveryFailure:
    """Map transport/API errors to retry, rate-limit, dead-letter or unknown dispatch."""
    from aiogram.exceptions import (
        TelegramBadRequest,
        TelegramForbiddenError,
        TelegramNetworkError,
        TelegramRetryAfter,
        TelegramServerError,
    )

    text = str(exc)
    low = text.lower()
    if isinstance(exc, TelegramRetryAfter):
        retry_after = max(1, int(getattr(exc, "retry_after", 0) or 1))
        return DeliveryFailure("rate_limited", "rate_limit", text, retry_after)
    if isinstance(exc, TelegramForbiddenError):
        if "bot was blocked" in low or "bot was kicked" in low:
            code = "bot_blocked"
        elif "user is deactivated" in low or "chat not found" in low or "user not found" in low:
            code = "recipient_unreachable"
        elif "not enough rights" in low or "chat_write_forbidden" in low:
            code = "chat_forbidden"
        else:
            code = "delivery_forbidden"
        return DeliveryFailure(code, "dead_letter", text)
    if isinstance(exc, TelegramBadRequest):
        markup_markers = (
            "can't parse entities", "unsupported start tag", "can't find end",
            "button_data_invalid", "reply_markup", "inline keyboard",
        )
        if any(marker in low for marker in markup_markers):
            return DeliveryFailure("invalid_markup", "dead_letter", text)
        return DeliveryFailure("invalid_message", "dead_letter", text)
    if isinstance(exc, (TelegramNetworkError, TelegramServerError, ConnectionError, OSError)) \
            and not isinstance(exc, TimeoutError):
        return DeliveryFailure("telegram_unavailable", "retry", text)
    if isinstance(exc, TimeoutError):
        return DeliveryFailure("delivery_unknown", "unknown", text)
    if isinstance(exc, ValueError):
        return DeliveryFailure("invalid_request", "dead_letter", text)
    return DeliveryFailure("delivery_unknown", "unknown", text)


def _retry_delay(attempts: int, *, disposition: str | None = None, retry_after: int | None = None) -> int:
    from bot.config import settings

    if retry_after is not None:
        return min(86400, max(1, int(retry_after)))
    max_backoff = int(getattr(settings, "notification_max_backoff_seconds", 3600) or 3600)
    delay = min(max_backoff, 2 ** min(int(attempts), 11))
    if disposition == "unknown":
        delay = max(60, delay)
    return max(1, delay)


def finish(identifier, token, *, message_id=None, error=None, attempts=1,
           error_code=None, disposition=None, retry_after=None):
    now = datetime.now(timezone.utc)
    values = {"lease_token": None, "last_error": error}
    if error is None:
        values.update(status="delivered", delivered_at=now, message_id=message_id,
                      error_code=None, dead_lettered_at=None, outcome_unknown=False)
    else:
        max_attempts = _max_attempts()
        code = (error_code or "delivery_failed")[:64]
        if disposition == "unknown":
            values["outcome_unknown"] = True
        if disposition == "cancel":
            values.update(status="cancelled", cancelled_at=now, error_code=code)
        elif disposition == "dead_letter":
            values.update(status="dead_letter", dead_lettered_at=now, error_code=code)
        elif int(attempts) >= max_attempts:
            values.update(status="dead_letter", dead_lettered_at=now,
                          error_code=(error_code or "attempts_exhausted")[:64])
        else:
            delay = _retry_delay(attempts, disposition=disposition, retry_after=retry_after)
            values.update(status="pending", error_code=code,
                          available_at=now + timedelta(seconds=delay))
    with crm_db.session() as db, db.begin():
        result = db.execute(update(NotificationJob).where(
            NotificationJob.id == identifier, NotificationJob.status == "sending",
            NotificationJob.lease_token == token,
        ).values(**values))
        return result.rowcount == 1


def cancel_pending(db, identifiers, *, reason="cancelled"):
    if identifiers:
        now = datetime.now(timezone.utc)
        code = str(reason or "cancelled")[:64]
        db.execute(update(NotificationJob).where(
            NotificationJob.id.in_(identifiers),
            or_(NotificationJob.status == "pending", NotificationJob.status == "sending"),
        ).values(status="cancelled", lease_token=None, cancelled_at=now,
                 error_code=code, last_error=f"cancelled: {code}"[:1000]))


def cancel_claimed(identifier, token, *, reason="access_revoked"):
    """Cancel only this fenced attempt (used if authority disappears before I/O)."""
    now = datetime.now(timezone.utc)
    code = str(reason or "access_revoked")[:64]
    with crm_db.session() as db, db.begin():
        result = db.execute(update(NotificationJob).where(
            NotificationJob.id == identifier,
            NotificationJob.status == "sending",
            NotificationJob.lease_token == token,
        ).values(status="cancelled", lease_token=None, cancelled_at=now,
                 error_code=code, last_error=f"cancelled: {code}"[:1000]))
        return result.rowcount == 1


def recheck_claim_access(identifier, token) -> bool:
    """Revalidate authority in a fresh transaction right before the Telegram call."""
    from bot.notification_access import job_access_from_columns, validate_job_access

    with crm_db.session() as db, db.begin():
        job = db.scalar(select(NotificationJob).where(
            NotificationJob.id == identifier,
            NotificationJob.status == "sending",
            NotificationJob.lease_token == token,
        ))
        if job is None:
            return False
        access = job_access_from_columns(job)
        if not access.needs_check:
            return True
        allowed, reason = validate_job_access(db, access)
    if allowed:
        return True
    cancel_claimed(identifier, token, reason=reason or "access_revoked")
    return False


def _job_dict(job) -> dict:
    return {
        "id": job.id,
        "payload": dict(job.payload or {}),
        "status": job.status,
        "attempts": job.attempts,
        "available_at": job.available_at,
        "last_error": job.last_error,
        "error_code": job.error_code,
        "application_id": job.application_id,
        "order_id": job.order_id,
        "recipient_id": job.recipient_id,
        "required_role": job.required_role,
        "assignment_version": job.assignment_version,
        "sensitive": bool(job.sensitive),
        "cancelled_at": job.cancelled_at,
        "dead_lettered_at": job.dead_lettered_at,
        "outcome_unknown": bool(job.outcome_unknown),
    }


def dead_letter_jobs(*, limit=100) -> list[dict]:
    with crm_db.session() as db:
        rows = db.scalars(select(NotificationJob).where(
            NotificationJob.status == "dead_letter",
        ).order_by(NotificationJob.dead_lettered_at, NotificationJob.id).limit(limit)).all()
        return [_job_dict(row) for row in rows]


UNSAFE_REQUEUE_CODES = frozenset({"invalid_markup", "invalid_message", "invalid_request"})


def requeue_dead_letter(identifier, *, force=False) -> bool:
    """Requeue a dead-letter job; malformed payloads require an explicit operator ``force``."""
    now = datetime.now(timezone.utc)
    with crm_db.session() as db, db.begin():
        job = db.get(NotificationJob, identifier)
        if job is None or job.status != "dead_letter":
            return False
        if not force and (job.error_code or "") in UNSAFE_REQUEUE_CODES:
            return False
        job.status = "pending"
        job.attempts = 0
        job.available_at = now
        job.lease_token = None
        job.dead_lettered_at = None
        job.error_code = None
        return True


async def deliver_notifications(bot, *, limit=100):
    """Telegram timeouts are shorter than the claim lease; no SQL session spans I/O."""
    import asyncio
    import logging

    delivered = 0
    for _ in range(limit):
        claim = claim_one()
        if claim is None:
            break
        identifier, token, payload, attempts = claim
        try:
            signed_file_id = payload.pop("signed_file_id", None)
            if signed_file_id:
                from bot.file_download_token import signed_file_link_html

                app_id = payload.pop("signed_app_id", None)
                filename = payload.pop("filename", None) or "файл"
                payload["text"] = signed_file_link_html(
                    str(payload.get("text") or ""),
                    user_id=payload.get("chat_id"),
                    app_id=app_id,
                    file_id=signed_file_id,
                    filename=str(filename),
                )
                payload.pop("method", None)
            markup = payload.get("reply_markup")
            if markup:
                model = InlineKeyboardMarkup if "inline_keyboard" in markup else ReplyKeyboardMarkup
                payload["reply_markup"] = model.model_validate(markup)
            method = payload.pop("method", "send_message")
            if method not in {"send_message", "send_photo", "send_document", "upsert_card"}:
                raise ValueError("Unsupported notification method")
            if not recheck_claim_access(identifier, token):
                continue
            if method == "upsert_card":
                from bot.notification_cards import deliver_card

                sending = deliver_card(bot, payload)
            else:
                sending = getattr(bot, method)(**payload)
            result = await asyncio.wait_for(sending, timeout=45)
        except Exception as exc:
            failure = classify_delivery_error(exc)
            logging.getLogger(__name__).warning(
                "Notification delivery failed for %s [%s/%s]",
                identifier, failure.code, failure.disposition, exc_info=True,
            )
            finish(identifier, token, error=str(exc)[:1000], attempts=attempts,
                   error_code=failure.code, disposition=failure.disposition,
                   retry_after=failure.retry_after)
        else:
            if finish(identifier, token, message_id=getattr(result, "message_id", None)):
                delivered += 1
    return delivered


async def send_or_enqueue(bot, identifier, chat_id, text, *, reply_markup=None,
                          application_id=None, order_id=None, required_role=None,
                          assignment_version=None, sensitive=False):
    """Notification producers persist intent atomically; test adapters send directly."""
    db = current_session()
    if db is None:
        return await bot.send_message(chat_id, text, reply_markup=reply_markup)
    # Pending flags are cleared atomically by the producer. Separate business
    # occurrences must remain deliverable even if their text is identical.
    enqueue(db, identifier[:100] + ":" + uuid4().hex, chat_id=chat_id, text=text,
            reply_markup=reply_markup, application_id=application_id,
            order_id=order_id, required_role=required_role,
            assignment_version=assignment_version, sensitive=sensitive)
    return None


async def notification_delivery_loop(bot):
    import asyncio
    import logging

    while True:
        try:
            await deliver_notifications(bot)
        except Exception:
            logging.getLogger(__name__).exception("Notification queue worker failed")
        await asyncio.sleep(1)
