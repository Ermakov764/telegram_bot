#!/usr/bin/env python3
import tempfile
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
from bot.application_details import parse_customer_deadline, validate_application_details, required_attachments
from bot.application_attachments import attachments_kb

now=datetime(2026,1,1,0,0,tzinfo=timezone.utc)
assert parse_customer_deadline('02.01.2026 04:00',now)=='2026-01-02T01:00:00+00:00'
try: parse_customer_deadline('02.01.2026 02:00',now)
except ValueError: pass
else: raise AssertionError('short deadline accepted')
with tempfile.TemporaryDirectory() as tmp:
    storage.DATA_DIR=Path(tmp); storage.DATA_FILE=Path(tmp)/'store.json'
    st=storage.MemoryStore(); app=storage.ApplicationDraft(id='app',customer_telegram_id=1,detailed_form=True,work_type_code='lab',topic='Тема',description='—',discipline='Физика',customer_deadline_at=(datetime.now(timezone.utc)+timedelta(days=3)).isoformat())
    st.applications[app.id]=app
    assert validate_application_details(app) and st.submit_application(app.id) is None
    app.work_details={'complexity':'средняя','positions':[{'topic':'Тема','discipline':'Физика'}]}
    assert validate_application_details(app)
    app.draft_attachments=[{'file_id':'f'}]
    assert validate_application_details(app) is None
    assert len(attachments_kb(app).inline_keyboard[0])==1
    assert st.submit_application(app.id) and st.submit_application(app.id) is None
    thesis=storage.ApplicationDraft(id='vak',customer_telegram_id=1,detailed_form=True,work_type_code='article_vak1',topic='Тема',description='—',discipline='История',customer_deadline_at=(datetime.now(timezone.utc)+timedelta(days=3)).isoformat(),parts_count=2,work_details={'parts':['Часть 1','Часть 2']},draft_attachments=[{'file_id':'1'}])
    assert required_attachments(thesis)==1 and validate_application_details(thesis) is None
    for code in ('article_vak1', 'article_vak2', 'article_vak3'):
        thesis.work_type_code = code
        thesis.parts_count = 0
        thesis.work_details = {}
        assert validate_application_details(thesis) is None
    thesis.draft_attachments.append({'file_id':'2'})
    assert validate_application_details(thesis) is None
    formatting=storage.ApplicationDraft(id='fmt',customer_telegram_id=1,detailed_form=True,work_type_code='formatting',topic='Тема',description='—',discipline='Информатика',customer_deadline_at=(datetime.now(timezone.utc)+timedelta(days=3)).isoformat(),work_details={'page_count':12},draft_attachments=[{'file_id':'f'}])
    assert validate_application_details(formatting) is None
print('OK: deadline, structured fields, attachments and legacy submission')
