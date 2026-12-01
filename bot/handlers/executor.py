from aiogram import F, Router
from aiogram.types import Message

from bot.storage import store

router = Router(name="executor")


@router.message(F.text == "Предложения")
async def offers_stub(message: Message) -> None:
    if store.get_role(message.from_user.id) != "executor":  # type: ignore[union-attr]
        await message.answer("Доступно исполнителю.")
        return
    await message.answer(
        "Тест: здесь будут офферы (accept/reject).\n"
        "После accept — материалы заказчика как файлы, без чата с заказчиком."
    )


@router.message(F.text == "Мои заказы")
async def orders_stub(message: Message) -> None:
    if store.get_role(message.from_user.id) != "executor":  # type: ignore[union-attr]
        return
    await message.answer("Тест: список заказов in_progress / quality_review.")