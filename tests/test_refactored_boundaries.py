"""Regression coverage for extracted transport and persistence boundaries."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from bot.api_errors import call_domain, call_domain_async
from bot.domain_errors import DomainError, ErrorCode
from bot.manager_delivery_service import validate_legacy_delivery_indices
from bot.payment_verify_contract import validate_manager_payment_confirm
from bot.material_upload_service import store_material_file


def test_payment_validation_is_domain_error_and_http_adapter_preserves_status():
    app = SimpleNamespace(payment_receipt_version="current")
    payload = {"receiptVersion": "old", "actualAmount": 100, "bankConfirmed": True}
    with pytest.raises(DomainError) as error:
        validate_manager_payment_confirm(app, payload)
    assert error.value.code == ErrorCode.CONFLICT
    with pytest.raises(HTTPException) as error:
        call_domain(validate_manager_payment_confirm, app, payload)
    assert error.value.status_code == 409


def test_delivery_validation_remains_fail_closed():
    submission = {"files": [{"file_id": "file"}], "file_reviews": {"0": {"state": "omit"}}}
    with pytest.raises(DomainError) as error:
        validate_legacy_delivery_indices(submission, [0])
    assert error.value.code == ErrorCode.CONFLICT


def test_failed_ufs_upload_never_falls_back_to_telegram():
    async def run():
        telegram = AsyncMock()
        with (
            patch("bot.material_upload_service.ufs_enabled", return_value=True),
            patch(
                "bot.ufs_upload.mirror_to_ufs_or_fail",
                new=AsyncMock(side_effect=RuntimeError("ufs offline")),
            ),
            patch("bot.payment_receipt_upload.store_receipt_in_telegram", new=telegram),
        ):
            with pytest.raises(RuntimeError, match="ufs offline"):
                await store_material_file(
                    None,
                    application_id="app",
                    actor_id=1,
                    name="file.pdf",
                    raw=b"test",
                    idempotency_key="upload",
                    source="crm",
                )
            telegram.assert_not_awaited()

    asyncio.run(run())


def test_customer_link_telegram_fallback_uses_numeric_actor():
    async def run():
        telegram = AsyncMock(return_value=("telegram-file", "document"))
        bot = object()
        with (
            patch("bot.material_upload_service.ufs_enabled", return_value=False),
            patch("bot.payment_receipt_upload.store_receipt_in_telegram", new=telegram),
        ):
            record = await store_material_file(
                bot,
                application_id="app",
                actor_id="customer:123",
                name="file.pdf",
                raw=b"test",
                idempotency_key="upload",
                source="customer_link",
            )
            assert record == {"file_id": "telegram-file", "kind": "document"}
            assert telegram.await_args.args[:2] == (bot, 123)

    asyncio.run(run())


def test_async_domain_error_maps_delivery_failure():
    async def fail():
        raise DomainError(ErrorCode.DELIVERY_FAILED, "delivery failed")

    with pytest.raises(HTTPException) as error:
        asyncio.run(call_domain_async(fail))
    assert error.value.status_code == 502


def test_bulk_transfer_reports_domain_failure_and_continues():
    from bot import admin_requests_service as service

    items = [SimpleNamespace(id="first", manager_id=2, expected_version=1, expected_manager_id=None), SimpleNamespace(id="second", manager_id=2, expected_version=1, expected_manager_id=None)]
    store = SimpleNamespace(applications={item.id: object() for item in items}, save=lambda: None)
    body = SimpleNamespace(reason="Transfer", items=items, reconcile_ack=True)
    with (
        patch.object(service.panel, "revision", return_value=1),
        patch.object(service.storage, "store", store),
        patch.object(service.panel, "owner", return_value=None),
        patch.object(
            service,
            "admin_reassign",
            side_effect=[DomainError(ErrorCode.CONFLICT, "Already assigned"), None],
        ),
    ):
        result = asyncio.run(service.admin_bulk_transfer(body, SimpleNamespace(telegram_id=1)))
    assert result["results"] == [
        {"id": "first", "ok": False, "error": "Already assigned"},
        {"id": "second", "ok": True},
    ]


@pytest.mark.parametrize(
    "filename, expected",
    [
        ("deck.pptx", "office"),
        ("notes.odt", "office"),
        ("document.docx", "office"),
        ("book.epub", "epub"),
        ("tables.xlsx", "spreadsheet"),
        ("archive.zip", "archive"),
    ],
)
def test_zip_container_uses_document_preview(filename, expected, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "services/file_service"))
    from app.processors.registry import preview_kind_for_mime

    assert preview_kind_for_mime("application/zip", filename) == expected


def test_rtf_uses_office_preview_when_detected_as_text(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "services/file_service"))
    from app.processors.registry import preview_kind_for_mime

    assert preview_kind_for_mime("text/rtf", "document.rtf") == "office"


@pytest.mark.parametrize(
    "kind, field",
    [
        ("spreadsheet", "sheets"),
        ("archive", "entries"),
        ("epub", "chapters"),
    ],
)
def test_structured_preview_metadata_is_publishable(kind, field, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "services/file_service"))
    from app.domain import _preview_requires_artifacts

    assert not _preview_requires_artifacts(kind, {field: []})
    assert _preview_requires_artifacts(kind, {})
    assert _preview_requires_artifacts("office", {field: []})
    assert _preview_requires_artifacts("image", {field: []})


@pytest.mark.parametrize("version, owner", [(2, None), (1, 3)])
def test_bulk_transfer_rejects_stale_preview(version, owner):
    from bot import admin_requests_service as service
    from bot.admin_api_schemas import BulkTransferIn

    body = BulkTransferIn(items=[{"id": "app", "manager_id": 2,
                                  "expected_version": 1, "expected_manager_id": None}], reason="Transfer")
    store = SimpleNamespace(applications={"app": object()}, save=lambda: None)
    with patch.object(service.storage, "store", store), patch.object(
        service.panel, "revision", return_value=version
    ), patch.object(service.panel, "owner", return_value=owner), patch.object(service, "admin_reassign") as transfer:
        result = asyncio.run(service.admin_bulk_transfer(body, SimpleNamespace(telegram_id=1)))
    transfer.assert_not_called()
    assert result["results"][0]["code"] == ErrorCode.CONFLICT
