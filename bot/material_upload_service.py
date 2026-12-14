"""Persist material bytes through the configured file backend."""

from bot.file_service_client import ufs_enabled
from bot.ufs_file_ref import ufs_file_id


async def store_material_file(bot, *, application_id, actor_id, name, raw, idempotency_key, source):
    if ufs_enabled():
        from bot.ufs_upload import mirror_to_ufs_or_fail

        version_id = await mirror_to_ufs_or_fail(
            scope_id=application_id,
            actor_id=actor_id,
            name=name,
            raw=raw,
            idempotency_key=idempotency_key,
            source=source,
        )
        return {
            "file_id": ufs_file_id(version_id),
            "ufs_version_id": version_id,
            "kind": "document",
        }

    from bot.payment_receipt_upload import store_receipt_in_telegram

    async def upload(client):
        telegram_id = int(str(actor_id).removeprefix("customer:"))
        return await store_receipt_in_telegram(client, telegram_id, raw, name, as_photo=False)

    if bot is None:
        from bot.bot_client import with_bot

        file_id, kind = await with_bot(upload)
    else:
        file_id, kind = await upload(bot)
    return {"file_id": file_id, "kind": kind}
