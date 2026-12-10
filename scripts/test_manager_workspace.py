"""Workspace persistence, authorization, idempotency and attachment regressions."""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from bot import storage
from bot.config import settings


async def main():
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = Path(directory) / 'store.json'
        settings.crm_use_pg_store = settings.crm_store_primary = settings.crm_normalized_store = False
        settings.crm_staff_from_db = False
        settings.webapp_dev_bypass = True
        settings.webapp_production = False
        settings.manager_telegram_ids = '2,4,6'
        settings.admin_telegram_ids = '4'
        storage.store = storage.MemoryStore()
        st = storage.store
        st.roles.update({2: 'manager', 4: 'administrator', 6: 'manager'})
        import bot.webapp_api as api
        import bot.manager_workspace_api as workspace
        workspace.admin_ids = lambda: {4}
        app = st.create_application(1)
        app.topic = 'Workspace test'
        app.status = 'awaiting_price'
        app.manager_panel['owner_id'] = 2
        other = st.create_application(1)
        other.status = 'awaiting_price'
        other.manager_panel['owner_id'] = 6
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://test', headers={'X-Dev-Manager-Id': '2'}) as client:
            prefix = '/api/manager/workspace'
            response = await client.put(prefix+'/preferences', json={'key':'pins','value':[app.id]})
            assert response.status_code == 200, response.text
            response = await client.put(prefix+'/preferences', json={'key':'pins','value':[other.id]})
            assert response.status_code == 403
            response = await client.post(prefix+'/reminders', json={'row':app.id,'text':'test','due':1})
            assert response.status_code == 200, response.text
            reminder = response.json()
            response = await client.get(prefix)
            assert reminder['id'] in [n['id'] for n in response.json()['notices']]
            response = await client.post(prefix+'/messages', data={'key':'retry-key','text':'hello','order':app.id}, files=[('files',('proof.pdf',b'%PDF-test','application/pdf'))])
            assert response.status_code == 200, response.text
            message_id = response.json()['id']
            response = await client.post(prefix+'/messages', data={'key':'retry-key','text':'hello','order':app.id}, files=[('files',('proof.pdf',b'%PDF-test','application/pdf'))])
            assert response.json()['id'] == message_id
            response = await client.post(prefix+'/messages', data={'key':'retry-key','text':'changed'})
            assert response.status_code == 409
            messages = (await client.get(prefix+'/messages')).json()['messages']
            assert len(messages) == 1
            file_id = messages[0]['files'][0]['id']
            assert (await client.get(prefix+'/files/'+file_id)).content == b'%PDF-test'
            assert (await client.get(prefix+'/files/'+file_id,headers={'X-Dev-Manager-Id':'6'})).status_code == 404
            assert (await client.get(prefix+'/staff/threads')).status_code == 403
            assert (await client.get(prefix+'/staff/threads',headers={'X-Dev-Admin-Id':'4'})).status_code == 200
            response = await client.post(prefix+'/staff/threads/2',headers={'X-Dev-Admin-Id':'4'},data={'key':'reply','text':'answer'})
            assert response.status_code == 200, response.text
            assert (await client.get(prefix)).json()['adminUnread'] == 1
            reply = await client.post(prefix+'/messages', data={'key':'quoted','text':'reply','reply_to':message_id})
            assert reply.status_code == 200, reply.text
            thread = (await client.get(prefix+'/messages')).json()['messages']
            assert thread[-1]['reply_to'] == message_id
            invalid = await client.post(prefix+'/messages', data={'key':'invalid-quote','text':'reply','reply_to':'missing'})
            assert invalid.status_code == 404
            storage.store.manager_workspace['2']['messages'].append({
                'id': 'legacy', 'sender': 4, 'text': 'announcement', 'order': '',
                'files': [], 'time': storage.utc_now_iso(), 'read': False,
            })
            response = await client.post(prefix+'/messages', data={'key':'after-announcement','text':'received'})
            assert response.status_code == 200, response.text
            response = await client.post(prefix+'/messages',data={'key':'bad','text':'file'},files=[('files',('virus.exe',b'MZ','application/octet-stream'))])
            assert response.status_code == 415
            loaded = storage.MemoryStore()
            assert loaded.manager_workspace['2']['preferences']['pins'] == [app.id]
            assert len(loaded.manager_workspace['2']['messages']) == 5
            from bot.crm_store import apply_payload_to_store
            from bot.crm_entities import AUX_KEYS
            assert 'manager_workspace' in AUX_KEYS and 'admin_disputes' in AUX_KEYS
            assert apply_payload_to_store(loaded, {
                'manager_workspace': storage.store.manager_workspace,
                'admin_disputes': [{'id': 'case-1'}],
                'admin_settings': {'example': True},
            })
            assert loaded.manager_workspace['2']['messages']
            assert loaded.admin_disputes[0]['id'] == 'case-1'
            assert loaded.admin_settings['example'] is True
            response = await client.get('/api/manager/requests',params={'quick':'pin','pinned':app.id,'ui_filter':'mine'})
            assert response.status_code == 200, response.text
            assert [r['id'] for r in response.json()['rows']] == [app.id]
            response = await client.post(prefix+'/issues', json={'row':app.id,'issue_type':'Техническая ошибка','text':'help'})
            assert response.status_code == 200, response.text
            issue = response.json()
            response = await client.post(prefix+f'/issues/{issue["id"]}/messages', json={'text':'details'})
            assert response.status_code == 200, response.text
            assert len((await client.get(prefix)).json()['issues']) == 1
            response = await client.put(prefix+'/preferences', json={'key':'reconcile','value':[app.id]})
            assert response.status_code == 200, response.text
            assert (await client.get(prefix)).json()['reconcile'] == [app.id]
            response = await client.post(prefix+'/issues', json={'row':other.id,'issue_type':'x','text':'nope'})
            assert response.status_code == 403
            app.manager_panel['owner_id'] = 6
            response = await client.post(prefix+'/messages',data={'key':'after-transfer','order':app.id,'text':'test'})
            assert response.status_code == 403
            assert not (await client.get(prefix)).json()['reminders']
            print('PASS: workspace permissions, persistence, reminders, filters, reply, files, issues, reconcile')


if __name__ == '__main__':
    asyncio.run(main())
