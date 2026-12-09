#!/usr/bin/env python3
"""File preview service contract (TZ §12.2)."""

import asyncio
import sys
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

import bot.storage as storage
from bot.config import settings
from bot.file_preview import build_preview, preview_capabilities


def test_build_preview_units() -> None:
    cap = preview_capabilities()
    assert ".pdf" in cap["inline"]
    assert ".zip" in cap["listing_only"]

    csv_raw = "a,b\n1,2\n".encode()
    body = build_preview(csv_raw, "t.csv")
    assert body["kind"] == "csv" and "1" in body["html"]

    text_body = build_preview(b"hello", "note.txt")
    assert text_body["kind"] == "text" and "hello" in text_body["text"]

    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("folder/readme.txt", b"inside")
    zip_body = build_preview(buf.getvalue(), "pack.zip")
    assert zip_body["kind"] == "zip"
    assert zip_body["entries"][0]["name"].endswith("readme.txt")

    media = build_preview(b"\x00" * 64, "clip.mp3", "audio/mpeg")
    assert media["kind"] == "media" and media["media_type"] == "audio"
    assert preview_capabilities()["features"]["pdf_visual"] is True

    try:
        import py7zr

        buf7 = BytesIO()
        with py7zr.SevenZipFile(buf7, "w") as archive:
            archive.writestr(b"7z-inside", "a.txt")
        seven = build_preview(buf7.getvalue(), "pack.7z")
        assert seven["kind"] == "7z"
    except ImportError:
        pass


async def test_capabilities_api() -> None:
    with tempfile.TemporaryDirectory() as directory:
        storage.DATA_DIR = Path(directory)
        storage.DATA_FILE = storage.DATA_DIR / "store.json"
        storage.store = storage.MemoryStore()
        settings.webapp_dev_bypass = True
        settings.manager_telegram_ids = "2"
        settings.bot_token = "123456:test"
        st = storage.store
        st.roles[2] = "manager"

        import bot.webapp_api as api

        transport = httpx.ASGITransport(app=api.app)
        headers = {"X-Dev-Manager-Id": "2"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
            caps = await client.get("/api/manager/files/preview-capabilities")
            assert caps.status_code == 200, caps.text
            data = caps.json()
            assert data["inline"]
            assert data["listing_only"]


async def main() -> None:
    test_build_preview_units()
    await test_capabilities_api()
    print("OK: manager file preview service")


if __name__ == "__main__":
    asyncio.run(main())