"""CRM-worker FSM writes commit with the handled event and its business changes."""
import json
from copy import deepcopy
from dataclasses import asdict

from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey
from aiogram.fsm.state import State

from bot.crm_transactions import current_session
from bot.telegram_inbox_models import TelegramDialog


class DialogStorage(BaseStorage):
    def __init__(self, previous: BaseStorage | None = None):
        self.previous = previous

    async def _row(self, key: StorageKey) -> TelegramDialog:
        db = current_session()
        if db is None:
            raise RuntimeError("Dialog access requires a CRM transaction")
        identifier = json.dumps(asdict(key), sort_keys=True)
        row = db.get(TelegramDialog, identifier)
        if row is None:
            # Read existing Redis FSM once to preserve dialogs opened before migration.
            state = await self.previous.get_state(key) if self.previous else None
            data = await self.previous.get_data(key) if self.previous else {}
            row = TelegramDialog(key=identifier, state=state, data=data)
            db.add(row)
            db.flush()
        return row

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        (await self._row(key)).state = state.state if isinstance(state, State) else state

    async def get_state(self, key: StorageKey) -> str | None:
        return (await self._row(key)).state

    async def set_data(self, key: StorageKey, data: dict) -> None:
        (await self._row(key)).data = deepcopy(data)

    async def get_data(self, key: StorageKey) -> dict:
        return deepcopy((await self._row(key)).data)

    async def close(self) -> None:
        if self.previous:
            await self.previous.close()
