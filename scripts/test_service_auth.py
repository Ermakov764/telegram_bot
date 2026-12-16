#!/usr/bin/env python3
"""Service-to-service authentication of the CRM internal API, on a real PostgreSQL database.

Needs CRM_DATABASE_URL (initialized) and CRM_TEST_DATABASE=1 (the test creates users, keys,
sessions and audit rows). Every rejection reason from bot/service_auth.py is exercised.
"""
import asyncio
import json
import os
import secrets
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from sqlalchemy import select

from bot import crm_db, service_auth
from bot.config import settings
from bot.crm_service_models import ServiceAudit, ServiceSession
from bot.crm_unit_of_work import transaction
from services.telegram_service.signing import signed_headers
from bot.storage import store
from bot.webapp_api import app


def run_transaction(operation):
    async def runner():
        async with transaction():
            return operation()

    return asyncio.run(runner())


class Harness:
    def __init__(self, client: TestClient):
        self.client = client
        self.keys = {
            "tg-main": secrets.token_urlsafe(40),
            "tg-readonly": secrets.token_urlsafe(40),
            "tg-rotated": secrets.token_urlsafe(40),
        }
        self.scopes = {
            "tg-main": ["identity.read", "session.issue", "application.read"],
            "tg-readonly": ["identity.read", "session.issue"],
            "tg-rotated": ["identity.read", "session.issue"],
        }
        self.request_ids: list[str] = []

    def keys_json(self, *kids: str) -> str:
        return json.dumps([
            {"kid": kid, "service": "telegram-service", "secret": self.keys[kid], "scopes": self.scopes[kid]}
            for kid in kids
        ])

    def call(self, method: str, path: str, *, kid: str, acting: int, body: dict | None = None,
             session: str | None = None, timestamp: int | None = None, nonce: str | None = None,
             send_body: bytes | None = None, sign_path: str | None = None):
        raw = b"" if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        request_id = uuid.uuid4().hex
        self.request_ids.append(request_id)
        headers = signed_headers(
            method=method, path=sign_path or path, body=raw, acting_user_id=acting, kid=kid,
            secret=self.keys.get(kid, secrets.token_urlsafe(40)).encode("utf-8"),
            request_id=request_id, session_token=session,
            timestamp=timestamp, nonce=nonce,
        )
        if body is not None:
            headers["Content-Type"] = "application/json"
        payload = raw if send_body is None else send_body
        return self.client.request(method, path, content=payload, headers=headers)

    def issue(self, kid: str, acting: int) -> str:
        response = self.call("POST", "/internal/v1/sessions", kid=kid, acting=acting, body={})
        assert response.status_code == 201, response.text
        return response.json()["data"]["session_token"]


def expect(response, status: int, code: str | None = None) -> dict:
    assert response.status_code == status, (response.status_code, response.text)
    body = response.json()
    if code is not None:
        assert body["error"]["code"] == code, body
    return body


def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("CRM_DATABASE_URL is required")
    if os.environ.get("CRM_TEST_DATABASE") != "1":
        raise SystemExit("Set CRM_TEST_DATABASE=1: the test creates users, keys and sessions")
    crm_db.init_crm_db()
    base = 550_000_000 + os.getpid() % 1_000_000
    customer, other_customer, executor, admin, stranger = base, base + 1, base + 2, base + 3, base + 4

    original_settings = {
        "crm_service_keys_json": settings.crm_service_keys_json,
        "executor_telegram_ids": settings.executor_telegram_ids,
        "admin_telegram_ids": settings.admin_telegram_ids,
    }
    settings.executor_telegram_ids = str(executor)
    settings.admin_telegram_ids = str(admin)

    def setup(op):
        def build():
            store.set_role(customer, "customer")
            store.set_role(other_customer, "customer")
            store.set_role(executor, "executor")
            store.set_role(admin, "administrator")
            app = store.create_application(customer)
            app.topic = "Тема заказчика"
            return app.id
        return build

    with TestClient(app) as client:
        harness = Harness(client)
        settings.crm_service_keys_json = harness.keys_json("tg-main", "tg-readonly", "tg-rotated")
        application_id = run_transaction(setup(None))

        session = harness.issue("tg-main", customer)
        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-main", acting=customer, session=session),
               200)
        print("OK: signed call with a session succeeds")

        expect(harness.call("POST", "/internal/v1/sessions", kid="tg-main", acting=customer, body={},
                            send_body=b'{"tampered":true}'), 401, "body_mismatch")
        print("OK: body changed after signing is rejected")

        expect(harness.call("GET", "/internal/v1/applications/x", kid="tg-main", acting=customer,
                            session=session, sign_path="/internal/v1/identity/me"), 401, "bad_signature")
        print("OK: signature is bound to the method and path")

        fixed_nonce = secrets.token_urlsafe(24)
        expect(harness.call("POST", "/internal/v1/sessions", kid="tg-main", acting=customer, body={},
                            nonce=fixed_nonce), 201)
        expect(harness.call("POST", "/internal/v1/sessions", kid="tg-main", acting=customer, body={},
                            nonce=fixed_nonce), 401, "replay")
        print("OK: a replayed request is rejected")

        # Nonce uniqueness is scoped to the service key: the same nonce string
        # may be used independently by two services, but never twice by one.
        shared_nonce = secrets.token_urlsafe(24)
        assert service_auth._consume_nonce("tg-main", shared_nonce) is True
        assert service_auth._consume_nonce("tg-readonly", shared_nonce) is True
        assert service_auth._consume_nonce("tg-main", shared_nonce) is False
        print("OK: nonce uniqueness is scoped to the service key")

        # Parallel registration of the same (kid, nonce) accepts exactly one.
        from concurrent.futures import ThreadPoolExecutor

        parallel_nonce = secrets.token_urlsafe(24)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(
                lambda _: service_auth._consume_nonce("tg-main", parallel_nonce), range(8)
            ))
        assert results.count(True) == 1, results
        assert results.count(False) == 7, results
        print("OK: parallel nonce registration accepts exactly one request")

        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-main", acting=customer, session=session,
                            timestamp=int(time.time()) - 300), 401, "stale_timestamp")
        print("OK: request outside the skew window is rejected")

        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-unknown", acting=customer,
                            session=session), 401, "unknown_key")
        print("OK: unknown key id is rejected")

        readonly_session = harness.issue("tg-readonly", customer)
        expect(harness.call("GET", f"/internal/v1/applications/{application_id}", kid="tg-readonly",
                            acting=customer, session=readonly_session), 403, "scope_denied")
        print("OK: key scope limits operations")

        owner = expect(harness.call("GET", f"/internal/v1/applications/{application_id}", kid="tg-main",
                                    acting=customer, session=session), 200)
        assert owner["data"]["topic"] == "Тема заказчика", owner
        other_session = harness.issue("tg-main", other_customer)
        expect(harness.call("GET", f"/internal/v1/applications/{application_id}", kid="tg-main",
                            acting=other_customer, session=other_session), 403, "object_access_denied")
        expect(harness.call("GET", "/internal/v1/applications/missing-id", kid="tg-main", acting=customer,
                            session=session), 404, "not_found")
        print("OK: an object is returned only to its owner")

        expect(harness.call("POST", "/internal/v1/sessions", kid="tg-main", acting=admin, body={}),
               403, "admin_channel_forbidden")
        expect(harness.call("POST", "/internal/v1/sessions", kid="tg-main", acting=stranger, body={}),
               403, "actor_not_authorized")
        print("OK: administration and users without a CRM role cannot use the service channel")

        executor_session = harness.issue("tg-main", executor)
        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-main", acting=executor,
                            session=executor_session), 200)
        settings.executor_telegram_ids = ""
        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-main", acting=executor,
                            session=executor_session), 403, "actor_not_authorized")
        settings.executor_telegram_ids = str(executor)
        print("OK: a blocked employee loses access on the next call, with a session still valid")

        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-main", acting=customer), 401,
               "session_required")
        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-readonly", acting=customer,
                            session=session), 401, "session_invalid")
        print("OK: a session is required and bound to the key that issued it")

        with crm_db.session() as db, db.begin():
            row = db.get(ServiceSession, service_auth._token_hash(session))
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-main", acting=customer, session=session),
               401, "session_expired")
        renewed = harness.issue("tg-main", customer)
        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-main", acting=customer, session=renewed), 200)
        expect(harness.call("POST", "/internal/v1/sessions/revoke", kid="tg-main", acting=customer, body={},
                            session=renewed), 200)
        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-main", acting=customer, session=renewed),
               401, "session_revoked")
        print("OK: sessions expire and can be revoked; renewal needs no /start")

        service_auth.revoke_key("tg-rotated", "test: compromised key")
        try:
            expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-rotated", acting=customer,
                                session=session), 401, "key_revoked")
        finally:
            service_auth.restore_key("tg-rotated")
        print("OK: a revoked key is rejected at once")

        settings.crm_service_keys_json = harness.keys_json("tg-main", "tg-readonly")
        expect(harness.call("GET", "/internal/v1/identity/me", kid="tg-rotated", acting=customer,
                            session=session), 401, "unknown_key")
        print("OK: removing a key from the registry ends its use without restart")

        with crm_db.session() as db:
            audit = db.scalars(select(ServiceAudit).where(
                ServiceAudit.request_id.in_(harness.request_ids))).all()
        outcomes = {row.outcome for row in audit}
        reasons = {row.reason for row in audit if row.outcome == "denied"}
        assert outcomes == {"allowed", "denied"}, outcomes
        for expected in ("body_mismatch", "bad_signature", "replay", "stale_timestamp", "unknown_key",
                         "scope_denied", "object_access_denied", "admin_channel_forbidden", "session_expired"):
            assert expected in reasons, (expected, reasons)
        print(f"OK: {len(audit)} decisions audited, denial reasons: {len(reasons)}")

        metrics = client.get("/metrics").text
        assert "service_auth_denied_total" in metrics and "service_auth_allowed_total" in metrics
        print("OK: denial and allow counters are exported")

    settings.crm_service_keys_json = original_settings["crm_service_keys_json"]
    settings.executor_telegram_ids = original_settings["executor_telegram_ids"]
    settings.admin_telegram_ids = original_settings["admin_telegram_ids"]


if __name__ == "__main__":
    main()
