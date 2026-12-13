"""Shared application and order status labels used by API and Telegram views."""

STATUS_RU = {
    "draft": "черновик",
    "awaiting_price": "ждёт цену",
    "quote_sent": "цена отправлена — нужно согласие",
    "needs_materials": "нужны материалы",
    "awaiting_requisites": "ожидает реквизитов",
    "awaiting_payment": "ждёт оплату",
    "payment_verification": "на проверке оплаты",
    "in_progress": "оплата подтверждена",
    "closed": "закрыта",
    "cancelled": "отменена",
}

ORDER_STATUS_RU = {
    "awaiting_stage_payment": "ожидается оплата следующей части",
    "awaiting_final_payment": "ожидает финального платежа",
    "final_payment_verification": "проверка финального платежа",
    "awaiting_executor": "ждёт исполнителя",
    "in_progress": "в работе",
    "revision": "на доработке",
    "quality_review": "на проверке",
    "reassignment_pending": "требуется переназначение",
    "quality_accepted": "работа принята менеджером",
    "delivered": "выдан",
    "payout_pending": "совершить оплату исполнителю",
    "refund_pending": "возврат оплаты заказчику",
    "closed": "закрыт",
    "cancelled": "отменён",
}

