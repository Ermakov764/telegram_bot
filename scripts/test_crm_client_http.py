#!/usr/bin/env python3
"""Telegram Service client against a CRM API running as a separate process over real HTTP.

Covers signing over the wire, automatic session renewal without /start, immediate effect of
a blocked employee, and bounded retries when the CRM API is unreachable.

Needs CRM_DATABASE_URL (initialized) and CRM_TEST_DATABASE=1.
"""
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot import crm_db, service_auth
from bot.crm_client import CRMClient, CRMError
from bot.crm_service_models import ServiceSession
from bot.crm_unit_of_work import transaction
from bot.storage import store


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(url: str, timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2).close()
            return
        except Exception:
            time.sleep(0.5)
    raise AssertionError(f"CRM API did not start: {url}")


async def create_customer_with_application(customer: int) -> str:
    async with transaction():
        store.set_role(customer, "customer")
        app = store.create_application(customer)
        app.topic = "Реальный HTTP"
        return app.id


async def block_customer(customer: int) -> None:
    async with transaction():
        store.roles.pop(customer, None)


async def expire_sessions(customer: int) -> None:
    with crm_db.independent_session() as db, db.begin():
        for row in db.query(ServiceSession).filter(ServiceSession.telegram_id == customer).all():
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)


async def revoke_sessions(customer: int) -> None:
    service_auth.revoke_user_sessions(customer)


async def scenario(base_url: str, kid: str, secret: str, customer: int) -> None:
    application_id = await create_customer_with_application(customer)
    async with CRMClient(base_url, kid=kid, secret=secret) as client:
        identity = await client.identity(customer)
        assert identity == {"telegram_id": customer, "role": "customer"}, identity
        application = await client.application(customer, application_id)
        assert application["topic"] == "Реальный HTTP", application
        print("OK: signed calls over HTTP return the CRM view")

        first_token = client._sessions[customer].token
        await expire_sessions(customer)
        await client.identity(customer)
        assert client._sessions[customer].token != first_token
        print("OK: an expired session is renewed automatically, without /start")

        await revoke_sessions(customer)
        await client.application(customer, application_id)
        print("OK: a revoked session is replaced once and the call succeeds")

        await block_customer(customer)
        try:
            await client.identity(customer)
        except CRMError as error:
            assert error.status == 403 and error.code == "actor_not_authorized", error
            print("OK: a blocked user loses access on the next call")
        else:
            raise AssertionError("blocked user still has access")


async def unreachable_scenario(kid: str, secret: str, customer: int) -> None:
    from bot.crm_client import _Session

    async with CRMClient(f"http://127.0.0.1:{free_port()}", kid=kid, secret=secret,
                         timeout_seconds=3, connect_timeout_seconds=1, get_retries=2) as client:
        client._sessions[customer] = _Session(
            token="previously-issued", expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
        started = time.monotonic()
        try:
            await client.identity(customer)
        except CRMError as error:
            assert error.code == "crm_unavailable" and error.status == 503, error
        else:
            raise AssertionError("unreachable CRM must fail")
        elapsed = time.monotonic() - started
        assert 0.5 <= elapsed < 15, f"GET retries took {elapsed:.2f}s"
    print(f"OK: idempotent GET is retried with backoff, then fails with a typed error ({elapsed:.2f}s)")


def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("CRM_DATABASE_URL is required")
    if os.environ.get("CRM_TEST_DATABASE") != "1":
        raise SystemExit("Set CRM_TEST_DATABASE=1: the test creates users and sessions")
    crm_db.init_crm_db()
    kid, secret = "tg-http", secrets.token_urlsafe(40)
    port = free_port()
    keys = json.dumps([{"kid": kid, "service": "telegram-service", "secret": secret,
                        "scopes": ["identity.read", "session.issue", "application.read"]}])
    env = dict(os.environ)
    env.update({
        "BOT_TOKEN": "123456:placeholder-token",
        "WEBAPP_HOST": "127.0.0.1",
        "WEBAPP_PORT": str(port),
        "WEBAPP_LISTEN": "1",
        "WEBAPP_NGROK_AUTO": "0",
        "CRM_SERVICE_KEYS_JSON": keys,
    })
    log = tempfile.NamedTemporaryFile("w+", suffix="-crm-api.log", delete=False)
    api = subprocess.Popen([sys.executable, "-m", "bot.crm_api_main"], cwd=ROOT, env=env,
                           stdout=log, stderr=subprocess.STDOUT)
    try:
        base_url = f"http://127.0.0.1:{port}"
        wait_for(base_url + "/health")
        customer = 440_000_000 + os.getpid() % 1_000_000
        asyncio.run(scenario(base_url, kid, secret, customer))
        asyncio.run(unreachable_scenario(kid, secret, customer))
    finally:
        api.kill()
        api.wait(timeout=30)
        log.close()


if __name__ == "__main__":
    main()
