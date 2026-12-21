"""Legacy document access must survive enabling external object storage."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from starlette.requests import Request


def test_legacy_document_download_with_ufs_enabled(monkeypatch):
    from bot import file_service_client, manager_files_api, webapp_files

    monkeypatch.setattr(file_service_client, "ufs_enabled", lambda: True)
    read = AsyncMock(return_value=(b"legacy document", "text/plain", "old.txt"))
    monkeypatch.setattr(webapp_files, "read_telegram_file", read)
    request = Request({"type": "http", "headers": [], "query_string": b""})
    response = asyncio.run(manager_files_api.serve_catalog_file(
        SimpleNamespace(id="legacy"), {"file_id": "telegram-file", "name": "old.txt"}, request,
    ))
    assert response.body == b"legacy document"
    read.assert_awaited_once_with("telegram-file")


def test_legacy_document_preview_with_ufs_enabled(monkeypatch):
    from bot import file_service_client, manager_files_api, webapp_files

    monkeypatch.setattr(file_service_client, "ufs_enabled", lambda: True)
    monkeypatch.setattr(manager_files_api, "resolve_file", lambda *args: (
        SimpleNamespace(id="legacy"), {"file_id": "telegram-file", "name": "old.txt"},
    ))
    read = AsyncMock(return_value=(b"legacy document", "text/plain", "old.txt"))
    monkeypatch.setattr(webapp_files, "read_telegram_file", read)
    result = asyncio.run(manager_files_api.preview_manager_file("old", SimpleNamespace()))
    assert result["text"] == "legacy document"
    read.assert_awaited_once_with("telegram-file")
