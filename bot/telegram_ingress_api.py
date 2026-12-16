"""Authenticated transport ingress. Acceptance means the event is committed to PostgreSQL."""
import hashlib
import json

from aiogram.types import Update
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert
from starlette.concurrency import run_in_threadpool

from bot import crm_db
from bot.config import settings
from bot.service_auth import authenticate, audit_route_denial
from bot.telegram_inbox_models import TelegramInbox
from services.telegram_service.protocol import INGRESS_PATH, INGRESS_SCOPE, update_actor

router = APIRouter()


class IncomingUpdate(BaseModel):
    bot_id: int = Field(gt=0)
    update: Update


def persist_update(bot_id: int, payload: dict, actor_id: int) -> bool:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with crm_db.independent_session() as db, db.begin():
        statement = insert(TelegramInbox).values(
            bot_id=bot_id, update_id=payload["update_id"], actor_id=actor_id,
            payload=payload, fingerprint=digest,
        ).on_conflict_do_nothing(index_elements=["bot_id", "update_id"]).returning(TelegramInbox.update_id)
        inserted = db.scalar(statement) is not None
        row = db.get(TelegramInbox, (bot_id, payload["update_id"]))
        if row.fingerprint != digest:
            raise HTTPException(409, detail={"code": "update_conflict", "message": "Update ID already has another payload"})
    return inserted


@router.post(INGRESS_PATH, status_code=202)
async def accept_update(request: Request, body: IncomingUpdate):
    call = await authenticate(request, INGRESS_SCOPE, needs_session=False)
    payload = body.update.model_dump(mode="json", by_alias=True, exclude_none=True)
    expected_bot = int(settings.bot_token.split(":", 1)[0])
    if body.bot_id != expected_bot or update_actor(payload) != call.acting_user_id:
        audit_route_denial(call, reason="update_identity_mismatch", status_code=403)
        raise HTTPException(403, detail={"code": "update_identity_mismatch", "message": "Update identity mismatch"})
    inserted = await run_in_threadpool(persist_update, body.bot_id, payload, call.acting_user_id)
    return {"success": True, "data": {"accepted": True, "duplicate": not inserted}, "error": None}
