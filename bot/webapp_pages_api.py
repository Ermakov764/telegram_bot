"""HTML entry points for the manager, admin, owner and customer panels."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from bot.config import settings
from bot.storage import store

WEBAPP_DIR = Path(__file__).resolve().parent.parent / "webapp" / "manager_chat"
CUSTOMER_PAYMENT_DIR = (
    Path(__file__).resolve().parent.parent / "webapp" / "customer" / "payment"
)
MANAGER_V2_DIR = WEBAPP_DIR.parent / "manager_v2"
ADMIN_DIR = WEBAPP_DIR.parent / "admin_v1"
OWNER_DIR = WEBAPP_DIR.parent / "superuser_v1"

router = APIRouter()

_MANAGER_V2_CSS_TAG_RE = re.compile(
    r'<link\s+rel="stylesheet"\s+href="/manager-static/([^"?]+)\?v=__BUILD__"\s*/?>'
)
_MANAGER_V2_JS_TAG_RE = re.compile(
    r'<script\s+src="/manager-static/([^"?]+)\?v=__BUILD__"\s*>\s*</script>'
)


@router.get("/customer/payment", response_class=HTMLResponse)
async def customer_payment_index() -> HTMLResponse:
    index = CUSTOMER_PAYMENT_DIR / "index.html"
    if not index.exists():
        raise HTTPException(404, "customer payment webapp not built")
    html = index.read_text(encoding="utf-8")
    try:
        build = int((CUSTOMER_PAYMENT_DIR / "app.js").stat().st_mtime)
    except OSError:
        build = 0
    html = html.replace("?v=__BUILD__", f"?v={build}")
    if settings.webapp_dev_bypass:
        for uid, role in store.roles.items():
            if role == "customer":
                html = html.replace(
                    "</head>",
                    f'  <meta name="dev-customer-id" content="{uid}" />\n  </head>',
                    1,
                )
                break
    return HTMLResponse(
        html,
        headers={"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"},
    )


async def manager_chat_index() -> HTMLResponse:
    index = WEBAPP_DIR / "index.html"
    if not index.exists():
        raise HTTPException(404, "webapp not built")
    html = index.read_text(encoding="utf-8")
    try:
        build = int((WEBAPP_DIR / "app.js").stat().st_mtime)
    except OSError:
        build = 0
    html = html.replace("?v=__BUILD__", f"?v={build}")
    if settings.webapp_dev_bypass and settings.manager_ids():
        mid = next(iter(settings.manager_ids()))
        html = html.replace(
            "</head>",
            f'  <meta name="dev-manager-id" content="{mid}" />\n  </head>',
            1,
        )
    return HTMLResponse(
        html,
        headers={"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"},
    )


def _manager_v2_bundle_names(kind: str) -> tuple[str, ...]:
    """Return the panel-v2 assets in the exact order used by index.html."""
    html = (MANAGER_V2_DIR / "index.html").read_text(encoding="utf-8")
    pattern = _MANAGER_V2_CSS_TAG_RE if kind == "css" else _MANAGER_V2_JS_TAG_RE
    return tuple(pattern.findall(html))


def _manager_v2_bundle(kind: str) -> tuple[bytes, str]:
    """Concatenate panel scripts/styles so a slow tunnel needs few requests.

    The Mini App is often opened through a free SSH tunnel.  Eighteen separate
    asset requests make the first render fragile: one stalled request leaves the
    panel blank.  Concatenating preserves the original execution order and lets
    GZipMiddleware compress a single response.
    """
    chunks: list[str] = []
    for name in _manager_v2_bundle_names(kind):
        path = (MANAGER_V2_DIR / name).resolve()
        if path.parent != MANAGER_V2_DIR.resolve() or not path.is_file():
            continue
        body = path.read_text(encoding="utf-8")
        # A top-level semicolon is harmless in JS but starts an invalid CSS
        # selector and swallows the first rule of the next file.
        suffix = "\n;\n" if kind == "js" else "\n"
        chunks.append(f"\n/* {name} */\n{body}{suffix}")
    media_type = "text/css; charset=utf-8" if kind == "css" else "text/javascript; charset=utf-8"
    return "".join(chunks).encode("utf-8"), media_type


@router.get("/manager-static/__bundle.css", include_in_schema=False)
@router.get("/manager-static/__bundle.js", include_in_schema=False)
async def manager_v2_bundle(request: Request) -> Response:
    kind = "css" if request.url.path.endswith(".css") else "js"
    body, media_type = _manager_v2_bundle(kind)
    return Response(
        content=body,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/")
@router.get("/manager-v2")
async def manager_index() -> HTMLResponse:
    html = (MANAGER_V2_DIR / "index.html").read_text(encoding="utf-8")
    build = max(int(path.stat().st_mtime) for path in MANAGER_V2_DIR.iterdir() if path.is_file())
    css_names = _manager_v2_bundle_names("css")
    js_names = _manager_v2_bundle_names("js")
    if css_names:
        html = _MANAGER_V2_CSS_TAG_RE.sub("", html)
        html = html.replace(
            "</head>",
            '<link rel="stylesheet" href="/manager-static/__bundle.css?v=__BUILD__"></head>',
            1,
        )
    if js_names:
        html = _MANAGER_V2_JS_TAG_RE.sub("", html)
        html = html.replace(
            "</head>",
            '<link rel="preload" as="script" href="/manager-static/__bundle.js?v=__BUILD__"></head>',
            1,
        )
        html = html.replace(
            "</body>",
            '<script src="/manager-static/__bundle.js?v=__BUILD__"></script></body>',
            1,
        )
    html = html.replace("__BUILD__", str(build))
    if settings.webapp_dev_bypass and not settings.webapp_production and settings.manager_ids():
        mid = min(settings.manager_ids())
        html = html.replace("</head>", f'<meta name="dev-manager-id" content="{mid}"></head>')
    shifts = "1" if settings.manager_shifts_enabled else "0"
    html = html.replace("</head>", f'<meta name="manager-shifts-enabled" content="{shifts}"></head>', 1)
    prod = "1" if settings.webapp_production else "0"
    html = html.replace("</head>", f'<meta name="webapp-production" content="{prod}"></head>', 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@router.get("/admin")
async def admin_panel_index() -> HTMLResponse:
    html = (ADMIN_DIR / "index.html").read_text(encoding="utf-8")
    build = max(int(path.stat().st_mtime) for path in ADMIN_DIR.iterdir() if path.is_file())
    html = html.replace("__BUILD__", str(build))
    if settings.webapp_dev_bypass and not settings.webapp_production:
        from bot.manager_workspace_api import admin_ids

        aids = sorted(admin_ids())
        if aids:
            html = html.replace(
                "</head>",
                f'<meta name="dev-admin-id" content="{aids[0]}"></head>',
                1,
            )
    shifts = "1" if settings.manager_shifts_enabled else "0"
    html = html.replace("</head>", f'<meta name="manager-shifts-enabled" content="{shifts}"></head>', 1)
    prod = "1" if settings.webapp_production else "0"
    html = html.replace("</head>", f'<meta name="webapp-production" content="{prod}"></head>', 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def _owner_index_html() -> str:
    html = (OWNER_DIR / "index.html").read_text(encoding="utf-8")
    build = max(int(path.stat().st_mtime) for path in OWNER_DIR.iterdir() if path.is_file())
    html = html.replace("__BUILD__", str(build))
    if settings.webapp_dev_bypass and not settings.webapp_production:
        from bot.staff_registry import staff_ids_for_role

        owner_ids = sorted(staff_ids_for_role("superuser"))
        if not owner_ids and settings.superuser_telegram_id.strip().isdigit():
            owner_ids = [int(settings.superuser_telegram_id.strip())]
        if owner_ids:
            html = html.replace(
                "</head>", f'<meta name="dev-admin-id" content="{owner_ids[0]}"></head>', 1
            )
    shifts = "1" if settings.manager_shifts_enabled else "0"
    html = html.replace("</head>", f'<meta name="manager-shifts-enabled" content="{shifts}"></head>', 1)
    prod = "1" if settings.webapp_production else "0"
    return html.replace("</head>", f'<meta name="webapp-production" content="{prod}"></head>', 1)


@router.get("/owner")
async def owner_panel_index() -> HTMLResponse:
    return HTMLResponse(_owner_index_html(), headers={"Cache-Control": "no-store"})


@router.get("/superuser")
async def superuser_panel_index() -> HTMLResponse:
    return HTMLResponse(_owner_index_html(), headers={"Cache-Control": "no-store"})


@router.get("/manager/staff-inbox")
async def staff_inbox_index() -> HTMLResponse:
    html = (MANAGER_V2_DIR / "staff-inbox.html").read_text(encoding="utf-8")
    build = max(int(path.stat().st_mtime) for path in MANAGER_V2_DIR.iterdir() if path.is_file())
    html = html.replace("__BUILD__", str(build))
    shifts = "1" if settings.manager_shifts_enabled else "0"
    html = html.replace("</head>", f'<meta name="manager-shifts-enabled" content="{shifts}"></head>', 1)
    prod = "1" if settings.webapp_production else "0"
    html = html.replace("</head>", f'<meta name="webapp-production" content="{prod}"></head>')
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@router.get("/manager/chat")
async def embedded_manager_chat() -> HTMLResponse:
    return await manager_chat_index()
