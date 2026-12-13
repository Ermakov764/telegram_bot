"""Executor-owned payout overview and receipt acknowledgement."""
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
import asyncio

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from bot.config import settings
from bot.identifiers import order_display
from bot.storage import store
from bot.webapp_auth import WebAppUser, is_executor, parse_init_data

router = APIRouter()
WEB_DIR = Path(__file__).resolve().parent.parent / 'webapp' / 'executor' / 'payments'


def payments_keyboard(payout_id: str = ''):
    base = (settings.webapp_public_url or '').rstrip('/')
    if not base:
        return None
    url = f'{base}/executor/payments'
    if payout_id:
        url += '?payout=' + quote(payout_id, safe='')
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text='Открыть выплату' if payout_id else 'Мои выплаты', web_app=WebAppInfo(url=url)
    )]])


async def executor_user(request: Request) -> WebAppUser:
    from bot.webapp_api import _init_data_from_request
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


def payout_row(payout, order):
    stage_index = payout.get('stage')
    app = store.applications.get(order.application_id)
    stage = None
    if isinstance(stage_index, int) and app and 0 <= stage_index < len(app.payment_stages):
        stage = app.payment_stages[stage_index]
    status = payout.get('status', 'pending')
    labels = {'pending': 'Укажите реквизиты', 'amount_pending': 'Сумма уточняется',
              'requisites_review': 'Подтвердите реквизиты', 'requisites_confirmed': 'Ожидаем перевод',
              'paid': 'Перевод отмечен менеджером', 'expected': 'Ожидается за работу'}
    label = labels.get(status, 'Ожидаем выплату')
    if payout.get('receipt_issue_at') and not payout.get('received_at'):
        label = 'Обращение о непоступлении отправлено'
    if payout.get('received_at'):
        label = 'Получение подтверждено'
    return {
        'id': payout['id'], 'order_id': order.id, 'number': order_display(order),
        'title': order.topic, 'stage': stage_index,
        'stage_name': (stage or {}).get('title') or (f'Этап {stage_index + 1}' if stage_index is not None else ''),
        'amount': payout.get('amount_kopecks'), 'status': status, 'label': label,
        'paid_at': payout.get('paid_at'), 'received_at': payout.get('received_at'),
        'issue_at': payout.get('receipt_issue_at'), 'requisites': payout.get('requisites', ''),
        'statement': payout.get('statement_payload') or payout.get('statement') or {},
        'has_receipt': status == 'paid' and bool((payout.get('receipt') or {}).get('file_id')),
    }


def payments_payload(uid):
    rows = []
    for payout in store.executor_payouts:
        order = store.orders.get(payout.get('order_id'))
        if order and payout.get('executor_id', order.executor_telegram_id) == uid:
            rows.append(payout_row(payout, order))
    for order in store.orders.values():
        if order.executor_telegram_id != uid or order.status in {'closed', 'cancelled'}:
            continue
        app = store.applications.get(order.application_id)
        payouts = [p for p in store.executor_payouts if p.get('order_id') == order.id]
        if app and app.payment_stages and app.manager_panel.get('settlement_per_stage'):
            for index, stage in enumerate(app.payment_stages):
                if (stage.get('executor_id') or uid) != uid or stage.get('paid_executor_at'):
                    continue
                if any(p.get('stage') == index for p in payouts):
                    continue
                rows.append(payout_row({'id': f'expected-{order.id}-{index}', 'stage': index,
                    'status': 'expected', 'amount_kopecks': stage.get('executor_fee_kopecks')}, order))
        elif not payouts:
            rows.append(payout_row({'id': f'expected-{order.id}', 'status': 'expected',
                                   'amount_kopecks': order.executor_payout_kopecks}, order))
    totals = {'expected': 0, 'pending': 0, 'paid': 0}
    for row in rows:
        category = row['status'] if row['status'] in {'expected', 'paid'} else 'pending'
        totals[category] += row['amount'] or 0
    rows.sort(key=lambda r: (r['status'] == 'paid', r['number'], r['stage'] if r['stage'] is not None else -1))
    return {'totals': totals, 'payouts': rows}


def send_manager_message(order, uid, text):
    row = store.add_executor_message(order.id, 'executor', uid, text=text)
    if order.executor_telegram_id != uid:
        # A previous executor's payout correspondence stays out of the new assignment.
        row['assignment_version'] = -1
        store.save()
    return row


@router.get('/executor/payments', response_class=HTMLResponse)
async def index():
    return HTMLResponse((WEB_DIR / 'index.html').read_text())


@router.get('/api/executor/payments')
async def listing(user: WebAppUser = Depends(executor_user)):
    return payments_payload(user.telegram_id)


class Feedback(BaseModel):
    action: str
    text: str = Field(default='', max_length=2000)


@router.post('/api/executor/payments/{payout_id}/feedback')
async def feedback(payout_id: str, body: Feedback, user: WebAppUser = Depends(executor_user)):
    payout, order = owned_payout(payout_id, user.telegram_id)
    if payout.get('status') != 'paid':
        raise HTTPException(409, 'Подтверждение доступно после перевода.')
    now = datetime.now(timezone.utc).isoformat()
    if body.action == 'received':
        if not payout.get('received_at'):
            payout['received_at'] = now
            send_manager_message(order, user.telegram_id,
                text=f'Подтверждаю получение выплаты {payout["id"][:8]} — {(payout.get("amount_kopecks") or 0) / 100:g} ₽.')
    elif body.action == 'missing':
        if payout.get('received_at'):
            raise HTTPException(409, 'Получение этой выплаты уже подтверждено.')
        if not payout.get('receipt_issue_at'):
            payout['receipt_issue_at'] = now
            send_manager_message(order, user.telegram_id,
                text=f'Деньги по выплате {payout["id"][:8]} не поступили. Сумма {(payout.get("amount_kopecks") or 0) / 100:g} ₽.\n{body.text.strip()}')
    else:
        raise HTTPException(422, 'Неизвестное действие')
    store.save()
    return payout_row(payout, order)


@router.post('/api/executor/payments/{payout_id}/requisites')
async def request_requisites(payout_id: str, user: WebAppUser = Depends(executor_user)):
    from bot.executor_payout import button, payout_target, payout_active
    from bot.webapp_api import _with_bot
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
        from bot.webapp_api import _with_bot
        from bot.webapp_files import download_telegram_file
        async def load(bot):
            return await download_telegram_file(bot, item['file_id'])
        from aiogram.exceptions import TelegramNetworkError
        try:
            raw, mime, _ = await asyncio.wait_for(_with_bot(load), timeout=20)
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
    send_manager_message(order, user.telegram_id, text='Вопрос по выплате\n' + text)
    return {'ok': True}
