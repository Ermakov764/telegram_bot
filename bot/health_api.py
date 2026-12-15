"""Liveness, readiness and metrics for the CRM API process.

Readiness checks only the dependencies this process needs: PostgreSQL always, Redis when it
is configured. Responses never include connection strings or secrets.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse

from bot.config import settings
from bot.observability import render_metrics

router = APIRouter()


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


def _check_postgres() -> str:
    from sqlalchemy import text

    from bot import crm_db

    if not crm_db.crm_pg_enabled():
        return "disabled"
    with crm_db.independent_session() as db:
        db.execute(text("SELECT 1"))
    return "ok"


def _check_redis() -> str:
    if not (settings.redis_url or "").strip():
        return "disabled"
    from redis import Redis

    Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2).ping()
    return "ok"


@router.get("/ready")
async def ready() -> JSONResponse:
    checks: dict[str, str] = {}
    for name, probe in (("postgres", _check_postgres), ("redis", _check_redis)):
        try:
            checks[name] = probe()
        except Exception:
            checks[name] = "unavailable"
    healthy = all(value in {"ok", "disabled"} for value in checks.values())
    return JSONResponse({"status": "ready" if healthy else "not_ready", "checks": checks},
                        status_code=200 if healthy else 503)


@router.get("/metrics")
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(render_metrics(), media_type="text/plain; version=0.0.4")
