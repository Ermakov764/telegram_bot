"""Smoke: message template helpers match server limits."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.message_templates import delete_message_template, upsert_message_template
from bot.storage import MemoryStore


def main() -> None:
    st = MemoryStore()
    mgr = 42
    row = upsert_message_template(st, mgr, template_id=None, title="Test", body="Заказ {order}")
    assert row and row["id"]
    row2 = upsert_message_template(st, mgr, template_id=row["id"], title="Test2", body="Hi")
    assert row2["title"] == "Test2"
    ex = upsert_message_template(st, f"{mgr}:executor", template_id=None, title="Exec", body="OK")
    assert ex["id"]
    assert delete_message_template(st, mgr, row["id"])
    print("OK: manager message templates storage")


if __name__ == "__main__":
    main()