from __future__ import annotations

import logging

from fastapi import FastAPI

from app.api.routes import public_router, router
from app.db import init_db
from app.storage.s3 import ensure_buckets
from app.workers.runner import start_worker_background

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Universal File Service", version="1.0.0")
app.include_router(public_router)
app.include_router(router)


def _guard_insecure_defaults() -> None:
    from app.config import settings

    weak = {"dev-internal-key", "change-me-internal", "change-me"}
    if settings.forbid_insecure_defaults and settings.internal_auth_key.strip() in weak:
        raise RuntimeError("UFS_FORBID_INSECURE_DEFAULTS: set UFS_INTERNAL_AUTH_KEY to a production secret")


@app.on_event("startup")
def startup() -> None:
    _guard_insecure_defaults()
    init_db()
    try:
        ensure_buckets()
    except Exception:
        logging.getLogger(__name__).warning("S3 buckets not ready at startup")
    app.state.worker_stop = start_worker_background()


@app.on_event("shutdown")
def shutdown() -> None:
    stop = getattr(app.state, "worker_stop", None)
    if stop:
        stop.set()