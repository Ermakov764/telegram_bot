"""Receipt service preserves both storage backends and expired upload cleanup."""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.payment_receipt_service import (
    payment_receipt_uploads, prune_payment_receipt_uploads, store_uploaded_receipt,
)


async def main():
    app = SimpleNamespace(payment_receipt_uploads=None)
    uploads = payment_receipt_uploads(app)
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    uploads.update({
        'expired': {'expires_at':'2000-01-01T00:00:00+00:00'},
        'invalid': {'expires_at':'invalid'},
        'active': {'expires_at':future},
        'complete': {'expires_at':'invalid', 'receipt':{'file_id':'saved'}},
    })
    prune_payment_receipt_uploads(app)
    assert set(uploads) == {'active', 'complete'}
    assert payment_receipt_uploads(app) is uploads
    args = dict(raw=b'receipt', filename='receipt.png', mime='image/png',
                scope_id='order', actor_id=3, idempotency_key='key', source='test')
    with patch('bot.file_service_client.ufs_enabled', return_value=True), patch(
        'bot.ufs_upload.mirror_to_ufs_or_fail', new=AsyncMock(return_value='version')
    ) as upload:
        result = await store_uploaded_receipt(**args)
        assert result['file_id'] == 'ufs:version'
        assert result['ufs_version_id'] == 'version'
        assert result['kind'] == 'document'
        assert upload.await_args.kwargs['idempotency_key'] == 'key'
    async def with_bot(operation):
        return await operation('bot')
    with patch('bot.file_service_client.ufs_enabled', return_value=False), patch(
        'bot.bot_client.with_bot', new=with_bot
    ), patch('bot.payment_receipt_upload.store_receipt_in_telegram',
             new=AsyncMock(return_value=('telegram-file', 'file'))) as upload:
        result = await store_uploaded_receipt(**args)
        assert result['file_id'] == 'telegram-file'
        assert 'ufs_version_id' not in result
        assert result['kind'] == 'file'
        assert result['size'] == len(args['raw'])
        assert result['mime'] == args['mime']
        assert result['name'] == args['filename']
        upload.side_effect = RuntimeError('unavailable')
        try:
            await store_uploaded_receipt(**args)
        except RuntimeError:
            pass
        else:
            raise AssertionError('Failed upload must not return a receipt')
    print('PASS receipt service: UFS, Telegram, upload failures and expiration')


if __name__ == '__main__':
    asyncio.run(main())
