"""Validate manager quote inputs before changing application state."""
from uuid import uuid4

from bot.crm_validators import date_value, money_integer as integer, require, text_value


def _validated_stages(plan, price, fee, customer_due):
    require(isinstance(plan, list) and 2 <= len(plan) <= 30, "Укажите от 2 до 30 этапов")
    stages = []
    previous_due = ""
    for stage in plan:
        require(isinstance(stage, dict), "Некорректный этап")
        stage_price = integer(stage.get("price"), "цену этапа", minimum=1)
        stage_fee = integer(stage.get("fee"), "вознаграждение этапа")
        require(stage_fee <= stage_price, "Вознаграждение этапа превышает его цену")
        client_due = date_value(stage.get("clientDue"), "срок заказчика для этапа")
        exec_due = date_value(stage.get("execDue"), "срок исполнителя для этапа")
        require(exec_due <= client_due <= customer_due and previous_due <= client_due, "Проверьте последовательность сроков этапов")
        previous_due = client_due
        stages.append({
            "id": uuid4().hex,
            "name": text_value(stage, "name", "название этапа", limit=300),
            "description": text_value(stage, "result", "результат этапа", limit=1000),
            "amount_rub": stage_price,
            "executor_fee_kopecks": stage_fee * 100,
            "customer_deadline": client_due,
            "executor_deadline": exec_due,
        })
    require(sum(stage["amount_rub"] for stage in stages) == price, "Суммы этапов должны совпадать с общей ценой")
    require(sum(stage["executor_fee_kopecks"] for stage in stages) == fee * 100, "Вознаграждения этапов должны совпадать с итогом")
    return stages


def validated_quote(payload):
    values = payload.get("values", payload)
    require(isinstance(values, dict), "Некорректная форма")
    price = integer(values.get("price"), "цену заказчика", minimum=1)
    fee = integer(values.get("fee"), "вознаграждение исполнителя")
    require(fee <= price, "Вознаграждение превышает цену заказчика")
    title = text_value(values, "orderTitle", "название", limit=300)
    description = text_value(values, "orderDesc", "техническое задание", limit=12000)
    requisites = text_value(values, "req", "реквизиты", limit=2000)
    customer_due = date_value(values.get("customerDeadline"), "срок заказчика")
    executor_due = date_value(values.get("executorDeadline") or values.get("customerDeadline"), "срок исполнителя")
    require(executor_due <= customer_due, "Срок исполнителя должен быть не позже срока заказчика")
    stages = None
    stage_mode = str(values.get("stageMode") or "single")
    if stage_mode == "stages":
        stages = _validated_stages(values.get("stagePlan"), price, fee, customer_due)
    elif stage_mode not in {"single", "fifty_fifty", "auto"}:
        require(False, "Неизвестный режим оплаты")
    return values, price, fee, title, description, requisites, customer_due, executor_due, stages, stage_mode
