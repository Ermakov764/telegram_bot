"""HTTP authentication dependencies shared by Mini App routers."""
from fastapi import HTTPException, Request

from bot.webapp_auth import (
    WebAppUser, dev_customer_from_headers, dev_user_from_headers,
    init_data_from_request, is_customer, is_manager, parse_init_data,
)


async def get_customer_webapp_user(request: Request) -> WebAppUser:
    dev = dev_customer_from_headers(dict(request.headers))
    if dev:
        return dev
    init_data = init_data_from_request(request)
    if not init_data:
        raise HTTPException(
            status_code=401,
            detail="Нет initData — закройте экран и откройте снова кнопкой «💳 Оплатить» в боте.",
        )
    user = parse_init_data(init_data)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="initData не прошёл проверку — /start в боте и снова «Оплатить».",
        )
    if not is_customer(user.telegram_id):
        raise HTTPException(status_code=403, detail="Доступ только для заказчика.")
    return user


async def get_webapp_user(request: Request) -> WebAppUser:
    dev = dev_user_from_headers(dict(request.headers))
    if dev:
        return dev
    init_data = init_data_from_request(request)
    if not init_data:
        raise HTTPException(
            status_code=401,
            detail="Нет initData — закройте панель и откройте снова кнопкой «📱 Панель» в боте (не по ссылке ngrok в браузере).",
        )
    user = parse_init_data(init_data)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="initData не прошёл проверку — /start в боте и снова «📱 Панель» (тот же аккаунт менеджера).",
        )
    if not is_manager(user.telegram_id):
        raise HTTPException(status_code=403, detail="Доступ только для менеджера.")
    return user
