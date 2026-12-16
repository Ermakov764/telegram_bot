"""Публичный HTTPS URL из локального ngrok API (:4040)."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger("bot")

_NGROK_API = "http://127.0.0.1:4040/api/tunnels"


def fetch_ngrok_https_url(timeout: float = 2.5) -> str | None:
    try:
        req = urllib.request.Request(_NGROK_API)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError, TimeoutError) as exc:
        log.debug("ngrok API недоступен: %s", exc)
        return None
    for t in data.get("tunnels") or []:
        url = (t.get("public_url") or "").strip().rstrip("/")
        if url.startswith("https://"):
            return url
    return None

def apply_ngrok_public_url() -> None:
    from bot.config import settings

    auto = settings.webapp_ngrok_auto
    live = fetch_ngrok_https_url()
    if live and (auto or not (settings.webapp_public_url or "").strip()):
        settings.webapp_public_url = live
        if auto:
            log.info("WEBAPP_PUBLIC_URL из ngrok: %s", live)
