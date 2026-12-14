"""Краткоживущие токены для скачивания файлов во внешнем браузере (без initData в URL)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from urllib.parse import quote

from bot.config import settings

FILE_DOWNLOAD_TOKEN_TTL_SEC = 20 * 60


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def make_file_download_token(user_id: int, app_id: str, file_id: str) -> str:
    exp = int(time.time()) + FILE_DOWNLOAD_TOKEN_TTL_SEC
    body = f"{exp}:{user_id}:{app_id}:{file_id}"
    secret = (settings.bot_token or "").encode("utf-8")
    sig = hmac.new(secret, body.encode("utf-8"), hashlib.sha256).digest()
    return f"{_b64url_encode(body.encode('utf-8'))}.{_b64url_encode(sig)}"


def verify_file_download_token(token: str, app_id: str, file_id: str) -> int | None:
    if not token or not settings.bot_token:
        return None
    try:
        body_part, sig_part = token.split(".", 1)
        body = _b64url_decode(body_part).decode("utf-8")
        exp_s, uid_s, a_id, f_id = body.split(":", 3)
        if a_id != app_id or f_id != file_id:
            return None
        if int(time.time()) > int(exp_s):
            return None
        secret = settings.bot_token.encode("utf-8")
        expected = hmac.new(secret, body.encode("utf-8"), hashlib.sha256).digest()
        got = _b64url_decode(sig_part)
        if not hmac.compare_digest(expected, got):
            return None
        return int(uid_s)
    except (ValueError, TypeError):
        return None


def make_file_download_url(
    user_id: int,
    app_id: str,
    file_id: str,
    *,
    filename: str = "",
    base_url: str | None = None,
) -> str | None:
    """Absolute signed UFS/webapp download URL for out-of-band notifications."""
    base = (base_url if base_url is not None else getattr(settings, "webapp_public_url", "") or "").strip().rstrip("/")
    if not base or not settings.bot_token or not user_id or not app_id or not file_id:
        return None
    token = make_file_download_token(int(user_id), str(app_id), str(file_id))
    url = (
        f"{base}/api/manager/applications/{quote(str(app_id), safe='')}"
        f"/files/{quote(str(file_id), safe='')}/content"
        f"?download=1&dl={quote(token, safe='.-_')}"
    )
    if filename:
        url += f"&name={quote(str(filename)[:200], safe='')}"
    return url


def signed_file_link_html(
    text: str,
    *,
    user_id: int | None,
    app_id: str | None,
    file_id: str,
    filename: str = "",
) -> str:
    """Append a signed link (never a raw Telegram file_id) to an HTML message."""
    from bot.formatting import escape_html

    body = (text or "").strip()
    url = (
        make_file_download_url(int(user_id), str(app_id), str(file_id), filename=filename)
        if user_id and app_id
        else None
    )
    if url:
        label = escape_html((filename or "файл").strip() or "файл")
        link = f'<a href="{escape_html(url)}">{label}</a>'
        return f"{body}\n\n📎 {link}" if body else f"📎 <b>Файл:</b> {link}"
    note = "📎 Файл доступен в панели менеджера."
    return f"{body}\n\n{note}" if body else note