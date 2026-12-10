#!/usr/bin/env python3
"""Проверки этапов через обработчики панели и Telegram с изолированным хранилищем."""
import asyncio
import importlib
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException, UploadFile
import bot.storage as storage
import bot.webapp_api as api
import bot.handlers.customer as customer
import bot.handlers.manager as manager
from bot.config import settings
from bot.customer_acceptance import notify_next_stage_payment
from bot.executor_notify import retry_stage_notifications
from bot.webapp_auth import WebAppUser


class State:
    def __init__(self, **data):
        self.data = data
        self.state = None

    async def get_state(self):
        return self.state

    async def set_state(self, value):
        self.state = value

    async def get_data(self):
        return dict(self.data)

    async def update_data(self, **data):
        self.data.update(data)

    async def clear(self):
        self.data = {}
        self.state = None


def callback(data, bot, user_id=1):
    return SimpleNamespace(
        data=data, bot=bot, from_user=SimpleNamespace(id=user_id),
        answer=AsyncMock(), message=SimpleNamespace(answer=AsyncMock()),
    )


async def expect_http(status, operation):
    try:
        await operation
    except HTTPException as error:
        assert error.status_code == status, error.detail
    else:
        raise AssertionError(f"Ожидался HTTP {status}")


async def main():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as patches:
        patches.enter_context(patch.object(storage, "DATA_DIR", Path(tmp)))
        patches.enter_context(patch.object(storage, "DATA_FILE", Path(tmp) / "store.json"))
        st = storage.MemoryStore()
        patches.enter_context(patch.object(storage, "store", st))
        for name in (
            "bot.webapp_api", "bot.webapp_manager_actions", "bot.webapp_inbox",
            "bot.webapp_order_inbox", "bot.customer_payment_view", "bot.customer_dialogue",
            "bot.customer_payment_report", "bot.handlers.customer", "bot.handlers.manager",
            "bot.executor_offers", "bot.executor_notify",
        ):
            patches.enter_context(patch.object(importlib.import_module(name), "store", st))
        patches.enter_context(patch("bot.application_status.default_store", st))
        for name, value in (
            ("executor_telegram_ids", "3"), ("manager_telegram_ids", "2"),
            ("bot_token", ""), ("webapp_public_url", ""),
        ):
            patches.enter_context(patch.object(settings, name, value))
        for name in (
            "bot.webapp_manager_actions.notify_customer_manager_reply",
            "bot.webapp_manager_actions.send_to_forum",
            "bot.payment_reject_followup.after_payment_rejected",
            "bot.executor_offers.notify_pending_offers",
            "bot.payment_receipt_delivery.pace_telegram_api",
            "bot.handlers.customer.refresh_customer_main_menu_keyboard",
            "bot.customer_acceptance.notify_close",
        ):
            patches.enter_context(patch(name, new=AsyncMock()))
        patches.enter_context(patch("bot.payment_receipt_delivery.forum_enabled", return_value=False))
        bot = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock(), send_document=AsyncMock())

        async def with_bot(operation):
            return await operation(bot)

        patches.enter_context(patch.object(api, "_with_bot", with_bot))
        upload = patches.enter_context(patch.object(api, "store_receipt_in_telegram", new=AsyncMock(return_value=("receipt", "file"))))
        st.roles.update({1: "customer", 2: "manager", 3: "executor"})
        app = st.create_application(1)
        app.work_type_code = "thesis_higher"
        st.submit_application(app.id)
        assert st.claim_application(app.id, 2)[0]
        manager_user = WebAppUser(2, None)
        customer_user = WebAppUser(1, None)
        stages = [{"description": f"Глава {i}", "amount_rub": i * 1000} for i in range(1, 4)]
        bad_quote = api.QuoteIn(price_rub=6000, payment_requisites="СБП", payment_stages=stages[:2])
        await expect_http(422, api.post_quote(app.id, bad_quote, manager_user))
        assert app.status == "awaiting_price" and not app.payment_stages
        quote = api.QuoteIn(price_rub=6000, payment_requisites="СБП", payment_stages=stages)
        await api.post_quote(app.id, quote, manager_user)
        await expect_http(400, api.post_quote(app.id, quote, manager_user))
        previous_acceptance = None
        previous_receipt = None

        def receipt_upload():
            file = patches.enter_context(tempfile.SpooledTemporaryFile(max_size=1024))
            file.write(b"%PDF-1.4 test")
            file.seek(0)
            return UploadFile(file, filename="receipt.pdf")

        async def report(stage_index):
            return await api.post_customer_report_paid(
                app.id, file=receipt_upload(),
                files=[], user=customer_user, payment_stage=stage_index,
            )

        for index in range(3):
            payload = await api.get_customer_payment_view(app.id, customer_user)
            assert payload["price_rub"] == stages[index]["amount_rub"]
            assert payload["current_stage"] == index and payload["can_submit"]
            if index:
                await expect_http(409, report(index - 1))
                state = State(payment_app_id=app.id, payment_stage=index - 1, payment_receipt_version=previous_receipt)
                message = SimpleNamespace(from_user=SimpleNamespace(id=1), answer=AsyncMock())
                await customer.customer_payment_receipt(message, state)
                assert not state.data and "Платёж изменился" in message.answer.call_args.args[0]
                assert not st.has_open_payment_verify(app.id)
            result = await report(index)
            assert result["payment_pending"] and not result["can_submit"]
            assert st.has_open_payment_verify(app.id)
            # Менеджер получает файл, сумму части и кнопки с версией текущего чека.
            receipt_call = next(call for call in reversed(bot.send_document.call_args_list) if call.args[:2] == (2, "receipt"))
            assert f"Платёж {index + 1} из 3" in receipt_call.kwargs["caption"]
            buttons = receipt_call.kwargs["reply_markup"].inline_keyboard
            assert all(button.callback_data.endswith(app.payment_receipt_version) for row in buttons[:1] for button in row)
            await expect_http(409, report(index))
            if previous_receipt:
                await expect_http(
                    409,
                    api.post_payment_confirm(
                        app.id,
                        api.ConfirmPaymentIn(receipt_version=previous_receipt, actual_amount=app.amount_due(), bank_confirmed=True),
                        manager_user,
                    ),
                )
                await expect_http(409, api.post_payment_reject(app.id, api.RejectPaymentIn(receipt_version=previous_receipt), manager_user))
            if index == 1:
                rejected_version = app.payment_receipt_version
                await api.post_payment_reject(app.id, api.RejectPaymentIn(receipt_version=rejected_version, note="Неверная сумма"), manager_user)
                assert app.status == "awaiting_payment" and not app.payment_receipt
                await report(index)
                await expect_http(
                    409,
                    api.post_payment_confirm(
                        app.id,
                        api.ConfirmPaymentIn(receipt_version=rejected_version, actual_amount=app.amount_due(), bank_confirmed=True),
                        manager_user,
                    ),
                )
            confirmation = api.ConfirmPaymentIn(
                receipt_version=app.payment_receipt_version,
                actual_amount=app.amount_due(),
                bank_confirmed=True,
            )
            await expect_http(403, api.post_payment_confirm(app.id, confirmation, WebAppUser(4, None)))
            await api.post_payment_confirm(app.id, confirmation, manager_user)
            await expect_http(400, api.post_payment_confirm(app.id, confirmation, manager_user))
            previous_receipt = app.payment_receipt_version
            order = st.order_for_application(app.id)
            if index == 0:
                offer = next(row for row in st.executor_offers if row["order_id"] == order.id)
                assert st.accept_executor_offer(offer["id"], executor_id=3)[0]
            else:
                bot.send_message.side_effect = RuntimeError("temporary failure")
                await retry_stage_notifications(bot, data_store=st)
                assert storage.MemoryStore().applications[app.id].payment_stages[index]["executor_notice_pending"]
                bot.send_message.side_effect = None
                await retry_stage_notifications(bot, data_store=st)
                assert bot.send_message.call_args.args[0] == 3
                assert f"части {index + 1}" in bot.send_message.call_args.args[1]
                count = bot.send_message.call_count
                await retry_stage_notifications(bot, data_store=st)
                assert bot.send_message.call_count == count
            assert order.executor_telegram_id == 3 and len(st.orders) == 1

            async def submit_and_deliver():
                row, error = st.submit_executor_work(order.id, 3, [{"file_id": f"work{index}", "name": "work.pdf"}], "")
                assert row and not error and row["stage"] == index
                assert st.review_executor_work(order.id, 2, "accept", "")[0]
                row["customer_delivered_indices"] = [0]
                assert st.advance_order(order.id, action="deliver_accepted")[0]
                acceptance = callback(f"cust:acceptwork:{order.id[:8]}:{order.review_delivery_token}", bot)
                await customer.customer_accept_work(acceptance)
                assert order.status == "delivered"  # Файлы ещё не открыты.
                await customer.customer_work_file(callback(f"cust:workfile:{order.id[:8]}:{order.review_delivery_token}:0", bot))
                assert order.review_opened_token == order.review_delivery_token
                return acceptance

            acceptance = await submit_and_deliver()
            if previous_acceptance:
                await customer.customer_accept_work(previous_acceptance)
                assert app.current_stage == index and order.status == "delivered"
            if index == 1:
                await customer.customer_request_revision(callback(f"cust:revwork:{order.id[:8]}:{order.review_delivery_token}", bot))
                assert order.status == "in_progress" and app.current_stage == 1
                assert app.payment_stages[1]["status"] == "in_progress"
                assert not st.has_open_payment_verify(app.id)
                acceptance = await submit_and_deliver()
            if index < 2:
                bot.send_message.side_effect = RuntimeError("temporary failure")
            await customer.customer_accept_work(acceptance)
            bot.send_message.side_effect = None
            previous_acceptance = acceptance
            if index < 2:
                assert order.status == "awaiting_stage_payment" and app.current_stage == index + 1
                assert storage.MemoryStore().applications[app.id].payment_stages[index + 1]["customer_notice_pending"]
                await notify_next_stage_payment(bot, app, st)
                assert not app.payment_stages[index + 1]["customer_notice_pending"]
                assert st.submit_executor_work(order.id, 3, [{"file_id": "early"}], "")[0] is None
                assert not st.executor_payouts
        assert order.status == "payout_pending" and len(st.executor_payouts) == 1
        await customer.customer_accept_work(previous_acceptance)
        assert len(st.executor_payouts) == 1

        # Новый ввод цены очищает недописанный план другой заявки.
        another = st.create_application(1)
        another.work_type_code = "coursework"
        st.submit_application(another.id)
        st.claim_application(another.id, 2)
        state = State(payment_stages=stages)
        await manager.quote_start(callback(f"mgr:quote:{another.id}", bot, 2), state)
        assert state.data["payment_stages"] is None
        message = SimpleNamespace(text="0", from_user=SimpleNamespace(id=2), answer=AsyncMock())
        await manager.quote_send(message, state)
        assert state.state == manager.ManagerQuote.price
        message.text = "6000"
        await manager.quote_send(message, state)
        assert state.state == manager.ManagerQuote.requisites and state.data["payment_stages"] is None

        # Во время загрузки уже завершённый платёж не может попасть в следующий этап.
        another.status = "awaiting_price"
        st.set_quoted(another.id, 6000, payment_requisites="СБП", payment_stages=stages)

        async def changed_payment(*args, **kwargs):
            another.current_stage = 1
            return "stale-receipt", "file"

        upload.side_effect = changed_payment
        await expect_http(409, api.post_customer_report_paid(
            another.id, file=receipt_upload(), files=[],
            user=customer_user, payment_stage=0,
        ))
        assert not another.payment_receipt and not st.has_open_payment_verify(another.id)
    print("OK: staged API and Telegram flows, receipts, stale actions, revisions, retry notifications and quote isolation")


if __name__ == "__main__":
    asyncio.run(main())
