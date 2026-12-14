"""Outbox contracts preserve legacy events, retries and serialized delivery."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.crm_outbox import append_manager_outbox
from bot.manager_outbox_delivery import flush_outbox
from bot.notification_events import CURRENT_EVENT_VERSION


async def main():
    app = SimpleNamespace(id="app", manager_panel={})
    store = SimpleNamespace(save=Mock())
    bot = SimpleNamespace(send_message=AsyncMock(), send_document=AsyncMock())
    with (
        patch("bot.crm_outbox.crm_db.enqueue_outbox") as enqueue,
        patch("bot.crm_outbox.crm_db.mark_outbox") as mark,
    ):
        event = append_manager_outbox(app, kind="text", recipient=2, text="<hello>")
        assert event["id"] and event["pending"]
        assert event["schema_version"] == CURRENT_EVENT_VERSION
        enqueue.assert_called_once_with("app", event)
        bot.send_message.side_effect = RuntimeError("network unavailable")
        with patch("bot.manager_outbox_delivery.log"):
            await flush_outbox(store, app, bot)
        assert event["pending"]
        assert mark.call_args.kwargs["status"] == "pending"
        bot.send_message.side_effect = None
        await asyncio.gather(flush_outbox(store, app, bot), flush_outbox(store, app, bot))
        assert bot.send_message.await_count == 2  # Failed attempt, then one successful delivery.
        bot.send_message.assert_awaited_with(2, "&lt;hello&gt;")
        assert not event["pending"]
        assert mark.call_args.kwargs["status"] == "completed"
        legacy = {"kind": "receipt", "pending": True, "recipient": 3,
                  "receipt": {"file_id": "file"}, "text": "Receipt"}
        app.manager_panel["outbox"].append(legacy)
        await flush_outbox(store, app, bot)
        bot.send_document.assert_awaited_once_with(3, "file", caption="Receipt")
        assert not legacy["pending"]

        # UFS-чек доставляется подписанной ссылкой, а не raw file_id.
        ufs_bot = SimpleNamespace(send_message=AsyncMock(), send_document=AsyncMock())
        ufs_app = SimpleNamespace(id="app-ufs", manager_panel={})
        append_manager_outbox(
            ufs_app, kind="receipt", recipient=3,
            receipt={"file_id": "ufs:v1", "name": "receipt.pdf"}, text="Receipt",
        )
        await flush_outbox(store, ufs_app, ufs_bot)
        ufs_bot.send_document.assert_not_awaited()
        ufs_bot.send_message.assert_awaited_once()
        ufs_text = ufs_bot.send_message.call_args.args[1]
        assert "ufs:v1" not in ufs_text
        assert ("/content" in ufs_text and "dl=" in ufs_text) or (
            "Файл доступен в панели менеджера" in ufs_text
        )
        assert not ufs_app.manager_panel["outbox"][0]["pending"]
        app.amount_due = lambda: 100
        app.customer_number = "K1"
        app.topic = "Topic"
        app.price_rub = 100
        app.status = "awaiting_payment"
        store.bump_customer_unread = Mock()
        quote = append_manager_outbox(app, kind="quote")
        with (
            patch("bot.customer_payment_webapp.customer_quote_notify_kb", return_value=None),
            patch("bot.customer_payment_webapp.upsert_customer_payment_notice", new_callable=AsyncMock) as notify,
            patch("bot.manager_outbox_delivery.log"),
        ):
            notify.side_effect = RuntimeError("network unavailable")
            await flush_outbox(store, app, bot)
            notify.side_effect = None
            await flush_outbox(store, app, bot)
            store.bump_customer_unread.assert_called_once_with("app")
            assert not quote["pending"]

        # Получатель потерял доступ: событие отменяется без сетевой отправки.
        revoked_app = SimpleNamespace(
            id="app-revoked", manager_panel={"outbox": []}, customer_telegram_id=1,
        )
        revoked_store = SimpleNamespace(
            applications={"app-revoked": revoked_app}, save=Mock(),
        )
        revoked_bot = SimpleNamespace(send_message=AsyncMock(), send_document=AsyncMock())
        revoked_event = append_manager_outbox(
            revoked_app, kind="text", recipient=3, text="Hello",
        )
        with (
            patch("bot.manager_delivery.manager_recipients_for_application", return_value=[2, 4]),
            patch("bot.manager_outbox_delivery.log"),
        ):
            await flush_outbox(revoked_store, revoked_app, revoked_bot)
        revoked_bot.send_message.assert_not_awaited()
        revoked_bot.send_document.assert_not_awaited()
        assert not revoked_event["pending"]
        assert revoked_event["cancelled_reason"] == "access_revoked"
        assert mark.call_args.kwargs["status"] == "cancelled"
    print("PASS outbox contracts, legacy receipts, retries, quote unread and serialization")


if __name__ == "__main__":
    asyncio.run(main())
