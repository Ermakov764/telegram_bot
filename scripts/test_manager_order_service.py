"""Shared order commands use the supplied store and preserve access and deadlines."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import manager_order_service as service
from bot.domain_models import ApplicationDraft, OrderDraft
from bot import manager_panel_work

assert "bot.webapp_api" not in sys.modules


async def main():
    order = OrderDraft(id="order", application_id="app", customer_telegram_id=1,
                       manager_telegram_id=2, executor_telegram_id=3, status="in_progress")
    store = SimpleNamespace(
        orders={order.id: order},
        order_for_application=Mock(return_value=order),
        find_order_by_id_prefix=Mock(return_value=order),
        manager_may_act_on_order=Mock(return_value=(True, "")),
        save=Mock(),
        resume_executor=Mock(return_value=(order, None)),
        _TERMINAL_ORDER_STATUSES={"closed", "cancelled"},
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    async def transport(operation):
        return await operation(bot)

    with patch.object(service, "with_bot", side_effect=transport):
        order.reminder_flags = {"deadline_soon": True, "deadline_overdue": True, "other": True}
        result = await service.set_order_deadline(store, "order", 2, "2027-01-01T15:00:00+03:00")
        assert result == {"deadline_at": "2027-01-01T12:00:00+00:00", "executor_notified": True}
        assert order.reminder_flags == {"other": True}
        bot.send_message.assert_awaited_once()
        for value in ("invalid", "2027-01-01T15:00:00"):
            try:
                await service.set_order_deadline(store, "order", 2, value)
            except HTTPException as error:
                assert error.status_code == 400
            else:
                raise AssertionError("Invalid deadline accepted")
        assert order.deadline_at == result["deadline_at"]
        await service.acknowledge_executor_acceptance(store, "prefix", 2)
        assert order.executor_acceptance_seen
        store.find_order_by_id_prefix.assert_called_with("prefix")
        await service.set_order_deadline(store, "order", 2, None)
        assert order.deadline_at is None

    with patch.object(service, "with_bot", new_callable=AsyncMock):
        assert await service.resume_order_executor(store, "order", 2) == {"ok": True}
        store.resume_executor.assert_called_once_with("order", 2)

    app = ApplicationDraft(id="app", customer_telegram_id=1)
    user = SimpleNamespace(telegram_id=2)
    app.customer_deadline_at = "2027-01-03T12:00:00+00:00"
    with patch.object(service, "with_bot", side_effect=transport):
        await manager_panel_work.order_deadline(
            store, app, user, {"deadline": "2027-01-02T15:00:00+03:00"}
        )
        assert order.deadline_at == "2027-01-02T12:00:00+00:00"
        await manager_panel_work.acceptance_seen(store, app, user, {})
        assert order.executor_acceptance_seen
    assert "bot.webapp_api" not in sys.modules

    order.status = "closed"
    try:
        await service.set_order_deadline(store, "order", 2, None)
    except HTTPException as error:
        assert error.status_code == 409
    else:
        raise AssertionError("Closed order deadline changed")
    store.find_order_by_id_prefix.return_value = None
    try:
        await service.acknowledge_executor_acceptance(store, "missing", 2)
    except HTTPException as error:
        assert error.status_code == 404
    else:
        raise AssertionError("Missing order accepted")

    store.manager_may_act_on_order.return_value = (False, "Forbidden")
    store.save.reset_mock()
    for operation, args in (
        (service.set_order_deadline, (None,)),
        (service.resume_order_executor, ()),
        (service.acknowledge_executor_acceptance, ()),
    ):
        try:
            await operation(store, "order", 9, *args)
        except HTTPException as error:
            assert error.status_code == 403
        else:
            raise AssertionError("Unauthorized command accepted")
    store.save.assert_not_called()
    print("Manager order service OK")


if __name__ == "__main__":
    asyncio.run(main())
