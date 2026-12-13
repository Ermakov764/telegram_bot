#!/usr/bin/env python3
"""End-to-end API checks for manager ownership, staged work and settlement."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from bot import bot_client
import bot.storage as storage
from bot.config import settings


async def main():
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = storage.DATA_DIR / 'store.json'
        storage.store = storage.MemoryStore()
        st = storage.store
        settings.manager_telegram_ids = '2,4'
        settings.executor_telegram_ids = '3,5'
        settings.webapp_dev_bypass = True
        settings.webapp_public_url = 'https://example.test'
        settings.bot_token = '123456:test'
        st.roles.update({1:'customer', 2:'manager', 3:'executor', 4:'manager', 5:'executor'})

        import bot.webapp_api as api
        import bot.manager_chat as manager_chat
        import bot.webapp_files as webapp_files
        from bot.customer_payment_view import customer_payment_payload

        fake_msg = SimpleNamespace(message_id=7, document=SimpleNamespace(file_id='uploaded'), delete=AsyncMock())
        bot = SimpleNamespace(send_message=AsyncMock(return_value=fake_msg), edit_message_text=AsyncMock(), send_document=AsyncMock(return_value=fake_msg), delete_message=AsyncMock())
        async def with_bot(operation):
            return await operation(bot)
        async def download(bot, file_id):
            return b'file content', 'application/pdf', 'work.pdf'
        delivered = []
        async def deliver(bot, **kwargs):
            delivered.append(kwargs['filename'])
            return True, True
        bot_client.with_bot = with_bot
        webapp_files.download_telegram_file = download
        manager_chat.deliver_attachment_to_customer = deliver

        application = st.create_application(1)
        application.topic = 'Диплом'
        application.description = 'Исследование'
        application.work_type_code = 'thesis_higher'
        application.work_type_name = 'Диплом ВО'
        application.customer_deadline_at = '2027-03-01T10:00:00+00:00'
        st.submit_application(application.id)

        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test', headers={'X-Dev-Manager-Id':'2'}) as client:
            for path in ('/', '/manager-v2', '/manager/chat', '/customer/payment'):
                page = await client.get(path)
                assert page.status_code == 200, path
                assert 'x-frame-options' not in page.headers, path
                assert page.headers['x-content-type-options'] == 'nosniff'
            health = await client.get('/api/health')
            assert health.headers['x-frame-options'] == 'SAMEORIGIN'

            async def snapshot():
                response = await client.get('/api/manager/bootstrap', params={'lite': False})
                assert response.status_code == 200, response.text
                return next(row for row in response.json()['rows'] if row['id'] == application.id)

            async def command(name, payload, key, *, version=None):
                row = await snapshot()
                return await client.post(f'/api/manager/requests/{application.id}/commands', json={'command':name, 'payload':payload}, headers={'If-Match':str(row['version'] if version is None else version), 'Idempotency-Key':key})

            free = await snapshot()
            assert free['status'] == 'new' and free['desc'] == ''
            claimed = await command('request.claim', {}, 'claim')
            assert claimed.status_code == 200, claimed.text
            send_msg = await command('message.send', {'role':'customer', 'text':'Здравствуйте, уточняю детали'}, 'chat-msg')
            assert send_msg.status_code == 200, send_msg.text
            detail = await client.get(f'/api/manager/requests/{application.id}')
            assert detail.status_code == 200
            assert detail.json()['messages'][f'{application.id}|customer'][-1]['text'] == 'Здравствуйте, уточняю детали'
            lite_boot = await client.get('/api/manager/bootstrap', params={'lite': True})
            assert lite_boot.status_code == 200
            lite_body = lite_boot.json()
            assert lite_body.get('lite') is True
            assert lite_body.get('messages') == {}
            lite_row = next(row for row in lite_body['rows'] if row['id'] == application.id)
            assert lite_row.get('_lite') is True
            replay = await client.post(f'/api/manager/requests/{application.id}/commands', json={'command':'request.claim', 'payload':{}}, headers={'If-Match':str(free['version']), 'Idempotency-Key':'claim'})
            assert replay.status_code == 200
            stale = await command('note.create', {'text':'stale'}, 'stale', version=free['version'])
            assert stale.status_code == 409

            values = {'price':'6000', 'fee':'3000', 'orderTitle':'Диплом', 'orderDesc':'Подготовить диплом', 'req':'СБП 2000', 'reqTemplate':'СБП {amount}', 'paymentComment':'Приложите чек', 'customerDeadline':'2027-03-01T13:00', 'executorDeadline':'2027-02-28T13:00', 'requireAcceptance':False, 'stageMode':'stages', 'stagePlan':[
                {'name':f'Этап {i}', 'result':f'Результат {i}', 'price':'2000', 'fee':'1000', 'clientDue':f'2027-02-{10+i:02d}T13:00', 'execDue':f'2027-02-{10+i:02d}T12:00'} for i in range(1, 4)]}
            created = await command('order.create', {'values':values}, 'quote')
            assert created.status_code == 200, created.text
            assert application.amount_due() == 2000
            assert application.customer_requisites() == 'СБП 2000'
            public = customer_payment_payload(application)
            assert 'executor_fee_kopecks' not in public['payment_stages'][0]
            assert public['payment_comment'] == 'Приложите чек'
            assert st.report_payment(application.id, receipt={'kind':'file', 'file_id':'receipt'})
            paid = await command('payment.verify', {'receiptVersion':application.payment_receipt_version, 'actualAmount':'2000', 'bankConfirmed':True}, 'verify')
            assert paid.status_code == 200, paid.text
            order = st.order_for_application(application.id)
            offer = next(offer for offer in st.executor_offers if offer['order_id'] == order.id and offer['executor_telegram_id'] == 3)
            accepted, error = st.accept_executor_offer(offer['id'], executor_id=3)
            assert accepted, error
            submission, error = st.submit_executor_work(order.id, 3, [{'file_id':'work', 'name':'work.pdf'}], 'Готово')
            assert submission, error
            row = await snapshot()
            result = row['paymentStages'][0]['resultVersions224'][-1]
            assert result['delivery'] is None
            result['files'][0]['state'] = 'approved'
            result['files'][0]['chosen'] = True
            review = await command('result.review', {'submissionId':submission['id'], 'decision':'accept', 'files':result['files'], 'feedback':''}, 'review')
            assert review.status_code == 200, review.text
            delivery = await command('result.deliver', {'submissionId':submission['id'], 'fileIds':[result['files'][0]['id']], 'note':'Работа готова'}, 'deliver')
            assert delivery.status_code == 200, delivery.text
            assert delivered == ['work.pdf'] and order.status == 'delivered'
            completed, error = st.accept_order_stage(order.id)
            assert completed, error
            assert application.current_stage == 1 and order.status == 'awaiting_stage_payment'
            payouts = [p for p in st.executor_payouts if p['order_id'] == order.id]
            assert len(payouts) == 1 and payouts[0]['stage'] == 0
            assert application.customer_requisites() == 'СБП 2000'
            payout = payouts[0]
            payout.update(status='requisites_confirmed', requisites='СБП', requisites_version='v1')
            row = await snapshot()
            upload = await client.post(f'/api/manager/requests/{application.id}/files', data={'category':'payout'}, files=[('files', ('receipt.pdf', b'pdf', 'application/pdf'))], headers={'If-Match':str(row['version']), 'Idempotency-Key':'upload-1'})
            assert upload.status_code == 200, upload.text
            file_id = upload.json()['uploadedIds'][0]
            replay_upload = await client.post(f'/api/manager/requests/{application.id}/files', data={'category':'payout'}, files=[('files', ('receipt.pdf', b'pdf', 'application/pdf'))], headers={'If-Match':str(row['version']), 'Idempotency-Key':'upload-1'})
            assert replay_upload.status_code == 200 and replay_upload.json()['uploadedIds'] == [file_id]
            payout_result = await command('payout.confirm', {'payoutId':payout['id'], 'requisitesVersion':'v1', 'fileIds':[file_id]}, 'payout')
            assert payout_result.status_code == 200, payout_result.text
            assert payout['status'] == 'paid' and order.status == 'awaiting_stage_payment'

            spec = await command('stage.update_spec', {'stage':1, 'text':'Уточнённая вторая часть', 'reason':'Дополнение условий'}, 'spec')
            assert spec.status_code == 200, spec.text
            assert application.payment_stages[1]['revision_state'] == 'pending'
            assert st.report_payment(application.id, receipt={'kind':'file', 'file_id':'receipt-2'})
            second_payment = await command('payment.verify', {'receiptVersion':application.payment_receipt_version, 'actualAmount':'2000', 'bankConfirmed':True}, 'verify-2')
            assert second_payment.status_code == 200, second_payment.text
            assert order.status == 'reassignment_pending'
            from bot.manager_stage_specs import stage_spec_callback
            stage = application.payment_stages[1]
            old_message = st.add_executor_message(order.id, 'executor', 3, 'Сообщение прошлого исполнителя')
            callback = SimpleNamespace(data=f"stagespec:{application.id[:8]}:1:{stage['spec_version']}:reject", from_user=SimpleNamespace(id=3), answer=AsyncMock(), message=SimpleNamespace(answer=AsyncMock()), bot=bot)
            await stage_spec_callback(callback)
            assert stage['revision_state'] == 'search'
            assert [offer['executor_id'] for offer in stage['spec_offers']] == [5]
            callback.data = f"stagespec:{application.id[:8]}:1:{stage['spec_version']}:accept"
            callback.from_user.id = 5
            await stage_spec_callback(callback)
            assert stage['revision_state'] == 'accepted' and order.status == 'in_progress'
            assert order.executor_telegram_id == 5
            new_message = st.add_executor_message(order.id, 'executor', 5, 'Сообщение нового исполнителя')
            panel = (await client.get('/api/manager/bootstrap', params={'lite': False})).json()
            chat = panel['messages'][f'{application.id}|executor']
            assert any(item.get('msgId') == new_message['id'] for item in chat)
            assert all(item.get('msgId') != old_message['id'] for item in chat)
            response = await command('message.send', {'role':'executor', 'text':'Ответ', 'replyToMsgId':new_message['id']}, 'executor-reply')
            assert response.status_code == 200, response.text
            assert response.json()['messages'][f'{application.id}|executor'][-1]['replyToMsgId'] == new_message['id']

            link = await command('materials.create_link', {}, 'link')
            assert link.status_code == 200, link.text
            token = application.manager_panel['share_token']
            assert (await client.get(f'/api/materials/{token}')).status_code == 200
            customer_upload = await client.post(f'/api/materials/{token}', data={'comment':'Исходные данные', 'operation_id':'customer-upload'}, files=[('files', ('source.txt', b'contents', 'text/plain'))])
            assert customer_upload.status_code == 200, customer_upload.text
            replay_customer = await client.post(f'/api/materials/{token}', data={'comment':'Исходные данные', 'operation_id':'customer-upload'}, files=[('files', ('source.txt', b'contents', 'text/plain'))])
            assert replay_customer.status_code == 200
            changed_customer = await client.post(f'/api/materials/{token}', data={'comment':'Исходные данные', 'operation_id':'customer-upload'}, files=[('files', ('other.txt', b'other', 'text/plain'))])
            assert changed_customer.status_code == 409
            revoke = await command('materials.revoke_link', {}, 'revoke')
            assert revoke.status_code == 200, revoke.text
            assert (await client.get(f'/api/materials/{token}')).status_code == 404

            transfer = await command('request.transfer', {'managerId':'4', 'reason':'Передача смены'}, 'transfer')
            assert transfer.status_code == 200, transfer.text
            denied = await client.get(f'/api/manager/applications/{application.id}/messages')
            assert denied.status_code == 403
            accepted = await client.get(f'/api/manager/applications/{application.id}/messages', headers={'X-Dev-Manager-Id':'4'})
            assert accepted.status_code == 200
            denied_file = await client.get(f'/api/manager/files/{file_id}/download')
            assert denied_file.status_code == 403
            assert (await client.get(f'/api/manager/orders/{order.id}')).status_code == 403
            assert application.manager_panel['owner_id'] == 4
            client.headers['X-Dev-Manager-Id'] = '4'
            for stage_index in (1, 2):
                if stage_index == 2:
                    assert st.report_payment(application.id, receipt={'kind':'file', 'file_id':'receipt-3'})
                    payment = await command('payment.verify', {'receiptVersion':application.payment_receipt_version, 'actualAmount':'2000', 'bankConfirmed':True}, 'verify-3')
                    assert payment.status_code == 200, payment.text
                    assert order.status == 'in_progress' and order.executor_telegram_id == 5
                submission, error = st.submit_executor_work(order.id, 5, [{'file_id':f'work-{stage_index}', 'name':f'work-{stage_index}.pdf'}], 'Готово')
                assert submission, error
                current = (await snapshot())['paymentStages'][stage_index]['resultVersions224'][-1]
                current['files'][0]['state'] = 'approved'
                current['files'][0]['chosen'] = True
                response = await command('result.review', {'submissionId':submission['id'], 'decision':'accept', 'files':current['files'], 'feedback':''}, f'review-{stage_index}')
                assert response.status_code == 200, response.text
                response = await command('result.deliver', {'submissionId':submission['id'], 'fileIds':[current['files'][0]['id']]}, f'deliver-{stage_index}')
                assert response.status_code == 200, response.text
                accepted, error = st.accept_order_stage(order.id)
                assert accepted, error
            assert order.status == 'payout_pending'
            remaining = [item for item in st.executor_payouts if item['status'] != 'paid']
            assert [item['stage'] for item in remaining] == [1, 2]
            for payout in remaining:
                payout.update(status='requisites_confirmed', requisites='СБП', requisites_version='v2')
                row = await snapshot()
                response = await client.post(f'/api/manager/requests/{application.id}/files', data={'category':'payout'}, files=[('files', ('receipt.pdf', b'pdf', 'application/pdf'))], headers={'If-Match':str(row['version']), 'Idempotency-Key':f"stage-upload-{payout['stage']}"})
                assert response.status_code == 200, response.text
                response = await command('payout.confirm', {'payoutId':payout['id'], 'requisitesVersion':'v2', 'fileIds':response.json()['uploadedIds']}, f"payout-{payout['stage']}")
                assert response.status_code == 200, response.text
            assert order.status == 'closed' and application.status == 'closed'

    print('OK: manager panel claims, quotes, delivery, staged payout, retry and transfer')


if __name__ == '__main__':
    asyncio.run(asyncio.wait_for(main(), timeout=20))
