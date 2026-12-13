"""Telegram entry points to the executor payments Mini App."""
from urllib.parse import quote
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from bot.config import settings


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
