"""Manager message and payment-requisites template endpoints."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from bot import storage
from bot.webapp_auth import WebAppUser, is_manager
from bot.webapp_dependencies import get_webapp_user
from bot.message_templates import (
    delete_message_template, list_message_templates,
    reorder_message_templates, upsert_message_template,
)
from bot.requisites_templates import delete_template, list_templates, upsert_template

router = APIRouter()


class RequisitesTemplateIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=3, max_length=2000)


class MessageTemplateIn(BaseModel):
    title: str = Field(min_length=1, max_length=40)
    body: str = Field(min_length=1, max_length=4000)


class TemplateOrderIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=80)


@router.get("/api/manager/requisites-templates")
async def get_requisites_templates(
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    rows = list_templates(storage.store, user.telegram_id)
    return {"templates": rows}


@router.post("/api/manager/requisites-templates")
async def post_requisites_template(
    body: RequisitesTemplateIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    row = upsert_template(
        storage.store,
        user.telegram_id,
        template_id=None,
        title=body.title,
        body=body.body,
    )
    return {"template": row}


@router.put("/api/manager/requisites-templates/{template_id}")
async def put_requisites_template(
    template_id: str,
    body: RequisitesTemplateIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    row = upsert_template(
        storage.store,
        user.telegram_id,
        template_id=template_id,
        title=body.title,
        body=body.body,
    )
    if not row:
        raise HTTPException(404, "Шаблон не найден")
    return {"template": row}


@router.delete("/api/manager/requisites-templates/{template_id}")
async def delete_requisites_template(
    template_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    if not delete_template(storage.store, user.telegram_id, template_id):
        raise HTTPException(404, "Шаблон не найден")
    return {"ok": True}


@router.get("/api/manager/global-message-templates")
async def get_global_message_templates(
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    from bot import global_macros

    if not is_manager(user.telegram_id):
        raise HTTPException(403, "Недостаточно прав")
    rows = global_macros.list_global_macros(storage.store)
    return {
        "customer": [r for r in rows if r.get("role") == "customer"],
        "executor": [r for r in rows if r.get("role") == "executor"],
    }


@router.get("/api/manager/message-templates")
async def get_message_templates(
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    rows = list_message_templates(storage.store, user.telegram_id)
    return {"templates": rows}


@router.get("/api/manager/executor-message-templates")
async def executor_message_templates(user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return {"templates": list_message_templates(storage.store, f"{user.telegram_id}:executor")}


@router.post("/api/manager/executor-message-templates")
async def create_executor_message_template(body: MessageTemplateIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return {"template": upsert_message_template(storage.store, f"{user.telegram_id}:executor", template_id=None, title=body.title, body=body.body)}


@router.put("/api/manager/executor-message-templates/order")
async def order_executor_message_templates(body: TemplateOrderIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    return {"templates": reorder_message_templates(storage.store, f"{user.telegram_id}:executor", body.ids)}


@router.put("/api/manager/executor-message-templates/{template_id}")
async def update_executor_message_template(template_id: str, body: MessageTemplateIn, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    row = upsert_message_template(storage.store, f"{user.telegram_id}:executor", template_id=template_id, title=body.title, body=body.body)
    if not row:
        raise HTTPException(404, "Шаблон не найден")
    return {"template": row}


@router.delete("/api/manager/executor-message-templates/{template_id}")
async def delete_executor_message_template(template_id: str, user: WebAppUser = Depends(get_webapp_user)) -> dict:
    if not delete_message_template(storage.store, f"{user.telegram_id}:executor", template_id):
        raise HTTPException(404, "Шаблон не найден")
    return {"ok": True}


@router.post("/api/manager/message-templates")
async def post_message_template(
    body: MessageTemplateIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    row = upsert_message_template(
        storage.store,
        user.telegram_id,
        template_id=None,
        title=body.title,
        body=body.body,
    )
    return {"template": row}


@router.put("/api/manager/message-templates/order")
async def put_message_templates_order(
    body: TemplateOrderIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    rows = reorder_message_templates(storage.store, user.telegram_id, body.ids)
    return {"templates": rows}


@router.put("/api/manager/message-templates/{template_id}")
async def put_message_template(
    template_id: str,
    body: MessageTemplateIn,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    row = upsert_message_template(
        storage.store,
        user.telegram_id,
        template_id=template_id,
        title=body.title,
        body=body.body,
    )
    if not row:
        raise HTTPException(404, "Шаблон не найден")
    return {"template": row}


@router.delete("/api/manager/message-templates/{template_id}")
async def delete_message_template_api(
    template_id: str,
    user: WebAppUser = Depends(get_webapp_user),
) -> dict:
    if not delete_message_template(storage.store, user.telegram_id, template_id):
        raise HTTPException(404, "Шаблон не найден")
    return {"ok": True}


