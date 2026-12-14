"""Administrator file routes and auth dependency stay separate from the webapp."""

import asyncio
import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException
from starlette.requests import Request

from bot.admin_api_deps import admin_user
from bot.admin_files_api import admin_preview_file, router

assert "bot.webapp_api" not in sys.modules
assert "bot.admin_panel_api" not in sys.modules

preview_source = inspect.getsource(admin_preview_file)
assert "await _with_bot(load)" in preview_source
assert "return build_preview(raw, item[\"name\"], mime)" in preview_source

paths = {route.path for route in router.routes}
assert router.prefix == "/api/admin"
assert "/api/admin/files/{file_id}/download" in paths
assert "/api/admin/files/{file_id}/preview" in paths
assert "/api/admin/files/{file_id}/sheets" in paths
assert "/api/admin/files/{file_id}/ufs/diff/jobs/{job_id}" in paths
assert len(router.routes) == 7

request = Request(
    {
        "type": "http",
        "method": "GET",
        "path": "/api/admin/files/x",
        "query_string": b"",
        "headers": [],
    }
)
try:
    asyncio.run(admin_user(request))
except HTTPException as exc:
    assert exc.status_code == 401
    assert "initData" in str(exc.detail)
else:  # pragma: no cover - defensive assertion
    raise AssertionError("admin_user must reject requests without initData")

print("PASS admin file routes and auth dependency are isolated")
