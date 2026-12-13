"""Manager presenters can be used without importing the HTTP monolith."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.domain_models import ApplicationDraft, OrderDraft
from bot.manager_presenters import (
    application_item,
    application_item_from_queue,
    message_item,
    order_item,
)

assert "bot.webapp_api" not in sys.modules

app = ApplicationDraft(
    id="app-12345678",
    customer_telegram_id=1,
    work_type_name="Диплом",
    topic="Тема",
    description="x" * 350,
    customer_number="C-1",
    status="in_progress",
    price_rub=1000,
)
order = OrderDraft(
    id="order-12345678",
    application_id=app.id,
    customer_telegram_id=1,
    manager_telegram_id=2,
    executor_telegram_id=3,
    status="delivered",
)
st = SimpleNamespace(
    applications={app.id: app},
    executor_payouts=[],
    application_queue_entry=Mock(return_value={"preview": "Последнее", "badges": ["new"]}),
    client_messages_for_app=Mock(return_value=[{"at": "2026-01-01T00:00:00+00:00", "text": "Привет"}]),
    application_claimed_by=Mock(return_value=2),
    manager_may_act_on_application=Mock(return_value=(True, "")),
    open_tasks_for_entity=Mock(return_value=[object()]),
    has_open_payment_verify=Mock(return_value=False),
    order_for_application=Mock(return_value=None),
    manager_may_act_on_order=Mock(return_value=(True, "")),
    _MANAGER_MAY_REFUSE_STATUSES={"awaiting_price"},
    _MANAGER_MAY_COMPLETE_STATUSES={"in_progress"},
    order_queue_entry=Mock(return_value={"preview": "Заказ", "badges": ["hot"]}),
    order_claimed_by=Mock(return_value=2),
    submissions_for_order=Mock(return_value=[]),
    executor_conversation=Mock(return_value=[]),
    _ORDER_MAY_REFUSE_STATUSES={"awaiting_executor"},
    _ORDER_MAY_CLOSE_STATUSES={"delivered"},
)

item = application_item(st, app, manager_telegram_id=2)
assert item["entity"] == "application"
assert item["id_short"] == "app-1234"
assert item["display_id"] == "C-1"
assert item["description"] == "x" * 300
assert item["last_preview"] == "Последнее"
assert item["queue_badges"] == ["new"]
assert item["claimed_by_me"] and not item["is_unclaimed"]
assert not item["can_claim"]
assert item["can_complete"] and not item["can_refuse"]

queued = application_item_from_queue(
    st,
    {"application_id": app.id, "preview": "Из очереди", "badges": ["queue"]},
    manager_telegram_id=2,
)
assert queued["last_preview"] == "Из очереди"
assert queued["queue_badges"] == ["queue"]

order_row = order_item(st, order, manager_telegram_id=2)
assert order_row["entity"] == "order"
assert order_row["application_id"] == app.id
assert order_row["claimed_by_me"]
assert order_row["can_complete"]

message = message_item(
    st,
    {
        "who": "client",
        "text": "Файл",
        "file_id": "file-1",
        "attachment_name": "ТЗ.pdf",
        "at": "2026-01-01T00:00:00+00:00",
    },
    application_id=app.id,
)
assert message["file_id"] == "file-1"
assert message["file_name"] == "ТЗ.pdf"
assert message["content_url"].endswith("/files/file-1/content")
assert "bot.webapp_api" not in sys.modules

print("PASS manager presenters are independent from the HTTP monolith")
