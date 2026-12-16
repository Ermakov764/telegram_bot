"""Panel HTML entry points live outside the webapp API monolith."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.webapp_pages_api import router

assert "bot.webapp_api" not in sys.modules

paths = {route.path for route in router.routes}
for path in (
    "/",
    "/manager-v2",
    "/manager/chat",
    "/manager-static/__bundle.css",
    "/manager-static/__bundle.js",
    "/customer/payment",
    "/admin",
    "/owner",
    "/superuser",
    "/manager/staff-inbox",
):
    assert path in paths, path

from fastapi.testclient import TestClient

import bot.webapp_api as webapp_api

with TestClient(webapp_api.app) as client:
    for path in (
        "/",
        "/manager/chat",
        "/static/app.js",
        "/static/styles.css",
        "/manager-static/__bundle.css",
        "/manager-static/__bundle.js",
        "/customer/payment",
        "/admin",
        "/owner",
        "/superuser",
        "/manager/staff-inbox",
    ):
        response = client.get(path)
        assert response.status_code == 200, (path, response.status_code, response.text[:120])

print("PASS panel HTML entry points are served by a dedicated router")
