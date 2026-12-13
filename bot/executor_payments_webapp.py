"""Executor-owned payout overview and receipt acknowledgement."""
from pathlib import Path
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from bot.identifiers import order_display
from bot.storage import store
from bot.payout_service import record_executor_feedback, send_manager_message
from bot.payout_view import payout_row, payments_payload
from bot.webapp_auth import WebAppUser, is_executor, parse_init_data

router = APIRouter()
WEB_DIR = Path(__file__).resolve().parent.parent / 'webapp' / 'executor' / 'payments'


async def executor_user(request: Request) -> WebAppUser:
    from bot.webapp_auth import init_data_from_request as _init_data_from_request
    user = parse_init_data(_init_data_from_request(request))
    if not user:
        raise HTTPException(401, 'Откройте «Мои выплаты» кнопкой в боте.')
    if not is_executor(user.telegram_id):
        raise HTTPException(403, 'Переключитесь на роль исполнителя в боте.')
    return user


def owned_payout(payout_id, uid):
    payout = next((p for p in store.executor_payouts if p.get('id') == payout_id), None)
    order = store.orders.get(payout.get('order_id')) if payout else None
    if not order or payout.get('executor_id', order.executor_telegram_id) != uid:
        raise HTTPException(404, 'Выплата не найдена')
    return payout, order


@router.get('/executor/payments', response_class=HTMLResponse)
async def index():
    return HTMLResponse((WEB_DIR / 'index.html').read_text())


@router.get('/api/executor/payments')
async def listing(user: WebAppUser = Depends(executor_user)):
    return payments_payload(store, user.telegram_id)


class Feedback(BaseModel):
    action: str
    text: str = Field(default='', max_length=2000)


@router.post('/api/executor/payments/{payout_id}/feedback')
async def feedback(payout_id: str, body: Feedback, user: WebAppUser = Depends(executor_user)):
    payout, order = owned_payout(payout_id, user.telegram_id)
    if payout.get('status') != 'paid':
        raise HTTPException(409, 'Подтверждение доступно после перевода.')
    if body.action not in {'received', 'missing'}:
        raise HTTPException(422, 'Неизвестное действие')
    try:
        record_executor_feedback(store, payout, order, user.telegram_id, body.action, body.text)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return payout_row(store, payout, order)


@router.post('/api/executor/payments/{payout_id}/requisites')
async def request_requisites(payout_id: str, user: WebAppUser = Depends(executor_user)):
    from bot.executor_payout import button, payout_target, payout_active
    from bot.bot_client import with_bot as _with_bot
    payout, order = owned_payout(payout_id, user.telegram_id)
    if not payout_active(order, payout):
        raise HTTPException(409, 'Изменение реквизитов недоступно.')
    action = 'review' if payout.get('status') == 'requisites_review' else 'requisites'
    async def send(bot):
        await bot.send_message(user.telegram_id, f'Реквизиты для выплаты по заказу {order_display(order)}',
            reply_markup=button('Проверить реквизиты', f'payexec:{action}:{payout_target(order, payout)}'))
    await _with_bot(send)
    return {'ok': True}


@router.get('/api/executor/payments/{payout_id}/receipt')
async def receipt(payout_id: str, user: WebAppUser = Depends(executor_user)):
    payout, order = owned_payout(payout_id, user.telegram_id)
    item = payout.get('receipt') or {}
    if payout.get('status') != 'paid' or not item.get('file_id'):
        raise HTTPException(404, 'Чек ещё не приложен.')
    version = item.get('ufs_version_id')
    if str(item['file_id']).startswith('ufs:'):
        version = item['file_id'][4:]
    if version:
        from bot.file_service_client import fetch_original, FileServiceError
        # Panel uploads are scoped to the application, payout API uploads to the order.
        scope = order.application_id if any(
            f.get('file_id') == item['file_id'] for f in
            getattr(store.applications.get(order.application_id), 'manager_panel', {}).get('files', [])
        ) else order.id
        try:
            raw, mime = await asyncio.to_thread(fetch_original, version, scope)
        except FileServiceError as exc:
            raise HTTPException(502, 'Не удалось загрузить чек. Попробуйте ещё раз.') from exc
    else:
        from bot.webapp_files import read_telegram_file
        from aiogram.exceptions import TelegramNetworkError
        try:
            raw, mime, _ = await asyncio.wait_for(read_telegram_file(item['file_id']), timeout=20)
        except (TelegramNetworkError, TimeoutError) as exc:
            raise HTTPException(504, 'Telegram временно не отвечает. Повторите загрузку чека.') from exc
    from bot.manager_chat import resolve_content_mime
    detected_mime = resolve_content_mime(raw, None, '')
    if detected_mime == 'application/octet-stream':
        detected_mime = resolve_content_mime(raw, mime, item.get('name', ''))
    safe_mime = detected_mime if detected_mime in {
        'image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/bmp', 'application/pdf'
    } else 'application/octet-stream'
    return Response(raw, media_type=safe_mime, headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


class ManagerMessage(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post('/api/executor/payments/orders/{order_id}/message')
async def manager_message(order_id: str, body: ManagerMessage, user: WebAppUser = Depends(executor_user)):
    order = store.orders.get(order_id)
    owns_payout = any(p.get('order_id') == order_id and p.get('executor_id') == user.telegram_id
                     for p in store.executor_payouts)
    if not order or (order.executor_telegram_id != user.telegram_id and not owns_payout):
        raise HTTPException(404, 'Заказ не найден')
    text = body.text.strip()
    if not text:
        raise HTTPException(422, 'Введите сообщение менеджеру.')
    send_manager_message(store, order, user.telegram_id, text='Вопрос по выплате\n' + text)
    return {'ok': True}
