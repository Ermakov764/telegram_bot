"""Bot resources are released on normal exit, startup failure and cancellation."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.bot_client import bot_session
from services.telegram_service.polling import run_polling
from bot.webapp_server import mini_app_server
from bot.config import settings


async def test_polling(exit_mode):
    bot = SimpleNamespace(id=123, session=SimpleNamespace(close=AsyncMock()))
    started = asyncio.Event()

    async def get_updates(**kwargs):
        started.set()
        if exit_mode == "error":
            raise RuntimeError("polling failed")
        await asyncio.Event().wait()

    bot.get_updates = get_updates
    with patch("bot.bot_client.make_bot", return_value=bot):
        async def run():
            async with bot_session("test") as client:
                await run_polling(client, SimpleNamespace())

        task = asyncio.create_task(run())
        await asyncio.wait_for(started.wait(), timeout=5)
        if exit_mode == "cancel":
            task.cancel()
        try:
            await task
        except RuntimeError:
            assert exit_mode == "error"
        except asyncio.CancelledError:
            assert exit_mode == "cancel"
    bot.session.close.assert_awaited_once()


async def test_webapp_shutdown():
    server = SimpleNamespace(should_exit=False)
    stopped = asyncio.Event()

    async def serve():
        while not server.should_exit:
            await asyncio.sleep(0)
        stopped.set()

    server.serve = serve
    with (
        patch.object(settings, "webapp_listen", True),
        patch.dict(sys.modules, {"bot.webapp_api": SimpleNamespace(app=object())}),
        patch("uvicorn.Server", return_value=server),
    ):
        try:
            async with mini_app_server():
                await asyncio.sleep(0)
                raise RuntimeError("polling startup failed")
        except RuntimeError:
            pass
        assert stopped.is_set()
        assert server.should_exit
    with patch.object(settings, "webapp_listen", False), patch("uvicorn.Server") as factory:
        async with mini_app_server():
            pass
        factory.assert_not_called()


async def test_manager_message_transport():
    from bot import webapp_api as api
    from bot.webapp_auth import WebAppUser

    application = SimpleNamespace(id="app", customer_telegram_id=1)
    store = SimpleNamespace(
        applications={"app": application},
        manager_may_act_on_application=Mock(return_value=(True, "")),
        inbox_row_by_msg_id=Mock(return_value=None),
    )
    bot = SimpleNamespace(session=SimpleNamespace(close=AsyncMock()))
    with (
        patch.object(api, "store", store),
        patch.object(settings, "bot_token", "test"),
        patch("bot.bot_client.make_bot", return_value=bot),
        patch.object(api, "deliver_to_customer", new_callable=AsyncMock) as deliver,
    ):
        deliver.return_value = (True, True)
        result = await api.post_message(
            "app",
            api.SendMessageIn(text=" Сообщение ", reply_to_msg_id="missing"),
            WebAppUser(2, None),
        )
        assert result == {"delivered": True, "application_id": "app"}
        deliver.assert_awaited_once_with(
            bot,
            application_id="app",
            customer_id=1,
            manager_id=2,
            text="Сообщение",
            reply_to_msg_id=None,
        )
        bot.session.close.assert_awaited_once()
        bot.session.close.reset_mock()
        deliver.side_effect = RuntimeError("delivery failed")
        try:
            await api.post_message("app", api.SendMessageIn(text="Сообщение"), WebAppUser(2, None))
        except RuntimeError:
            pass
        else:
            raise AssertionError("Delivery failure was suppressed")
        bot.session.close.assert_awaited_once()


def test_instance_lock():
    from services.telegram_service import app

    with (
        tempfile.TemporaryDirectory() as directory,
        patch.object(app.settings, "telegram_service_lock_path", Path(directory) / "data" / ".bot.lock"),
    ):
        lock_path = Path(directory) / "data" / ".bot.lock"
        with app._single_instance_lock():
            assert lock_path.read_text() == str(os.getpid())
            try:
                with app._single_instance_lock():
                    raise AssertionError("Second instance acquired the lock")
            except SystemExit:
                pass
            assert lock_path.read_text() == str(os.getpid())
        try:
            with app._single_instance_lock():
                raise RuntimeError("startup failed")
        except RuntimeError:
            pass
        with app._single_instance_lock():
            pass


async def main():
    for exit_mode in ("error", "cancel"):
        await test_polling(exit_mode)
    await test_webapp_shutdown()
    test_instance_lock()
    await test_manager_message_transport()
    print("PASS bot runtime, session cleanup, Mini App shutdown and instance lock")


if __name__ == "__main__":
    asyncio.run(main())
