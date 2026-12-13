"""Shared application and order status labels used by API and Telegram views."""

from bot.domain_statuses import ApplicationStatus, OrderStatus

STATUS_RU = {
    ApplicationStatus.DRAFT.value: "черновик",
    ApplicationStatus.AWAITING_PRICE.value: "ждёт цену",
    ApplicationStatus.QUOTE_SENT.value: "цена отправлена — нужно согласие",
    ApplicationStatus.NEEDS_MATERIALS.value: "нужны материалы",
    ApplicationStatus.AWAITING_REQUISITES.value: "ожидает реквизитов",
    ApplicationStatus.AWAITING_PAYMENT.value: "ждёт оплату",
    ApplicationStatus.PAYMENT_VERIFICATION.value: "на проверке оплаты",
    ApplicationStatus.IN_PROGRESS.value: "оплата подтверждена",
    ApplicationStatus.CLOSED.value: "закрыта",
    ApplicationStatus.CANCELLED.value: "отменена",
}

ORDER_STATUS_RU = {
    OrderStatus.AWAITING_STAGE_PAYMENT.value: "ожидается оплата следующей части",
    OrderStatus.AWAITING_FINAL_PAYMENT.value: "ожидает финального платежа",
    OrderStatus.FINAL_PAYMENT_VERIFICATION.value: "проверка финального платежа",
    OrderStatus.AWAITING_EXECUTOR.value: "ждёт исполнителя",
    OrderStatus.IN_PROGRESS.value: "в работе",
    OrderStatus.REVISION.value: "на доработке",
    OrderStatus.QUALITY_REVIEW.value: "на проверке",
    OrderStatus.REASSIGNMENT_PENDING.value: "требуется переназначение",
    OrderStatus.QUALITY_ACCEPTED.value: "работа принята менеджером",
    OrderStatus.DELIVERED.value: "выдан",
    OrderStatus.PAYOUT_PENDING.value: "совершить оплату исполнителю",
    OrderStatus.REFUND_PENDING.value: "возврат оплаты заказчику",
    OrderStatus.CLOSED.value: "закрыт",
    OrderStatus.CANCELLED.value: "отменён",
}

