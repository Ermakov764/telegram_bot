"""Single customer chat prompt and delivery feedback regressions."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import storage, customer_chat_panel
from bot.handlers import customer


async def main():
    with tempfile.TemporaryDirectory() as directory:
        with patch.object(storage, 'DATA_DIR', Path(directory)), patch.object(storage, 'DATA_FILE', Path(directory) / 'store.json'):
            store = storage.MemoryStore()
            app = store.create_application(10)
            app.topic = 'Экономика <тема>'
            app.customer_number = 'К000015'
            store.set_customer_active_dialog(10, app.id)
            store.set_customer_chat_panel(10, app.id, 12)
            store.set_customer_chat_hint(10, app.id, 13)
            bot = SimpleNamespace(delete_message=AsyncMock())
            message = SimpleNamespace(
                text='Работа К000015', message_id=14,
                chat=SimpleNamespace(id=10), bot=bot,
                answer=AsyncMock(return_value=SimpleNamespace(message_id=15)),
            )
            with patch.object(customer_chat_panel, 'store', store), patch.object(customer, 'store', store):
                await customer_chat_panel.open_customer_chat_panel(message, uid=10, application_id=app.id, app=app)
                message.answer.assert_awaited_once()
                text = message.answer.await_args.args[0]
                assert 'К000015' in text and '&lt;тема&gt;' in text
                assert 'Последнее' not in text and 'Статус' not in text
                keyboard = message.answer.await_args.kwargs['reply_markup']
                assert [row[0].text for row in keyboard.keyboard] == ['История переписки', 'Завершить переписку']
                assert {call.kwargs['message_id'] for call in bot.delete_message.await_args_list} == {12, 13, 14}
                assert store.get_customer_chat_hint(10, app.id) is None
                message.answer.reset_mock()
                with patch.object(customer, 'telegram_message_payload', return_value=('Здравствуйте', None, None)), patch.object(customer, 'customer_disallowed_media_reason', return_value=None), patch.object(customer, 'check_customer_send_quota', return_value=(True, '')), patch.object(customer, 'deliver_customer_message', new_callable=AsyncMock) as deliver:
                    deliver.return_value = (True, 'Отправлено')
                    await customer._deliver_customer_chat_messages([message], app_id=app.id, uid=10)
                    message.answer.assert_not_awaited()
                    deliver.return_value = (False, 'Не удалось отправить')
                    await customer._deliver_customer_chat_messages([message], app_id=app.id, uid=10)
                    message.answer.assert_awaited_once_with('Не удалось отправить')
    print('PASS: one chat prompt, context, controls, silent successful delivery and visible failures')


if __name__ == '__main__':
    asyncio.run(main())
