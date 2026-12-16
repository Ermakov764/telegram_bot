"""Customer navigation, copyable payment data and concurrent work contexts."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import storage
from bot.handlers import customer
from bot import customer_apps_list, customer_notify
from bot.keyboards import main_menu_kb
from bot.states import PaymentReceipt


async def main():
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / "store.json"
        st = storage.MemoryStore()
        st.roles[10] = "customer"
        with patch.object(storage, "store", st), patch.object(customer, "store", st), patch.object(customer_apps_list, "store", st), patch.object(customer_notify, "store", st):
            first = st.create_application(10)
            first.status = "awaiting_payment"
            second = st.create_application(10)
            first.topic = "Экономика"
            second.topic = "Практика"
            first.status = second.status = "awaiting_payment"
            second.customer_unread_manager = 2
            st.set_customer_active_dialog(10, first.id)
            labels = [button.text for row in main_menu_kb("customer", customer_unread=2).keyboard for button in row]
            assert "Мои заказы" in labels and "Сообщения (2)" in labels
            assert await customer_apps_list._apps_for_mode(10, "unread") == [second]
            assert customer_apps_list.parse_list_callback("cust:list:unread:1") == ("unread", 1)
            body = customer_notify._notify_body(second, kind="message", n=2, hint=None)
            assert "Практика" in body
            assert st.get_customer_active_dialog(10) == first.id
            assert customer.resolve_customer_dialog_app_id(10) == first.id
            callback = SimpleNamespace(from_user=SimpleNamespace(id=10), data=f"cust:pay:req:{second.id[:8]}", answer=AsyncMock(), message=SimpleNamespace(edit_text=AsyncMock()))
            with patch.object(storage.ApplicationDraft, "customer_requisites", return_value="Карта <123>\nБанк"), patch.object(storage.ApplicationDraft, "amount_due", return_value=8000):
                await customer.customer_pay_requisites(callback)
            text = callback.message.edit_text.await_args.args[0]
            assert "Практика" in text and "&lt;123&gt;" in text
            buttons = [button for row in callback.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row]
            assert any(button.copy_text and button.copy_text.text == "8000" for button in buttons)
            assert any(button.copy_text and button.copy_text.text == "Карта <123>\nБанк" for button in buttons)
            state = SimpleNamespace(get_state=AsyncMock(return_value=PaymentReceipt.waiting_file.state), get_data=AsyncMock(return_value={"payment_app_id":first.id}), set_state=AsyncMock())
            callback.data=f"cust:pay:ok:{second.id[:8]}"
            await customer.customer_pay_reported(callback,state)
            state.set_state.assert_not_awaited()
            assert callback.answer.await_args.kwargs["show_alert"]
            callback.data=f"cust:chat:{second.id[:8]}"
            await customer.customer_chat_start(callback,state)
            assert st.get_customer_active_dialog(10) == first.id
            st.manager_inbox.append({"type":"manager_out", "application_id":second.id,
                                     "customer_telegram_id":10, "customer_telegram_message_id":99})
            message = SimpleNamespace(from_user=SimpleNamespace(id=10),
                                      reply_to_message=SimpleNamespace(message_id=99, from_user=SimpleNamespace(is_bot=True)))
            chat_state = SimpleNamespace(get_data=AsyncMock(return_value={"application_id":first.id}),
                                         set_state=AsyncMock(), update_data=AsyncMock())
            with patch.object(customer, "_deliver_customer_chat_messages", new_callable=AsyncMock) as deliver:
                await customer._dispatch_customer_chat(message, chat_state, album=False)
                assert deliver.await_args.kwargs["app_id"] == second.id
    print("PASS: customer lists, unread filter, copy buttons, notification isolation and receipt context")


if __name__ == "__main__":
    asyncio.run(main())
