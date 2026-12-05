#!/usr/bin/env python3
"""История и шаблоны исполнителя остаются отдельными от клиентских."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
from bot.executor_dialogue import history_page
from bot.message_templates import list_message_templates, upsert_message_template

with tempfile.TemporaryDirectory() as tmp:
    storage.DATA_DIR = Path(tmp)
    storage.DATA_FILE = Path(tmp) / 'store.json'
    st = storage.MemoryStore()
    customer = list_message_templates(st, 1)
    executor = list_message_templates(st, '1:executor')
    assert any('чек' in r['title'].lower() for r in customer)
    assert not any('чек' in r['title'].lower() for r in executor)
    upsert_message_template(st, '1:executor', template_id=None, title='Свой', body='Исполнителю')
    assert not any(r['title'] == 'Свой' for r in list_message_templates(st, 1))
    order = storage.OrderDraft(id='order-id', application_id='app', customer_telegram_id=2)
    rows = [{'id':f'id{i}', 'sender':'manager', 'text':f'сообщение {i}', 'attachment': {'name':'файл.pdf','file_id':'file'} if i == 11 else None} for i in range(12)]
    text, kb, shown = history_page(order, rows, 0)
    assert [r['id'] for r in shown] == ['id7','id8','id9','id10','id11']
    assert 'сообщение 11' in text and 'сообщение 1\n' not in text
    assert any(b.callback_data == 'exec:file:id11' for line in kb.inline_keyboard for b in line)
    text, kb, shown = history_page(order, rows, 2)
    assert [r['id'] for r in shown] == ['id0','id1']
    assert any('Позже' in b.text for line in kb.inline_keyboard for b in line)
    print('OK: paginated executor history and separate templates')
