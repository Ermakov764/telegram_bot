#!/usr/bin/env python3
"""Customer draft lifecycle through the CRM internal API, on a real PostgreSQL database.

Covers PR 1 of the Telegram Service extraction: role selection for a brand-new user,
draft create/read/update with optimistic versioning, submit and idempotent re-submit.

Needs CRM_DATABASE_URL (initialized) and CRM_TEST_DATABASE=1.
"""
import asyncio
import json
import os
import secrets
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from bot import crm_db  # noqa: E402
from bot.config import settings  # noqa: E402
from bot.crm_unit_of_work import transaction  # noqa: E402
from services.telegram_service.signing import signed_headers  # noqa: E402
from bot.storage import store  # noqa: E402
from bot.webapp_api import app  # noqa: E402

SCOPES = [
    "identity.read", "session.issue", "application.read",
    "application.draft.create", "application.draft.read",
    "application.draft.update", "application.draft.delete", "application.submit", "role.select",
]


def run_transaction(operation):
    async def runner():
        async with transaction():
            return operation()

    return asyncio.run(runner())


class Harness:
    def __init__(self, client: TestClient, secret: str):
        self.client = client
        self.kid = "tg-draft"
        self.secret = secret

    def keys_json(self) -> str:
        return json.dumps([{
            "kid": self.kid, "service": "telegram-service", "secret": self.secret, "scopes": SCOPES,
        }])

    def call(self, method: str, path: str, *, acting: int, body: dict | None = None,
             session: str | None = None, idempotency_key: str | None = None):
        raw = b"" if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        headers = signed_headers(
            method=method, path=path, body=raw, acting_user_id=acting, kid=self.kid,
            secret=self.secret.encode("utf-8"), request_id=uuid.uuid4().hex, session_token=session,
        )
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if body is not None:
            headers["Content-Type"] = "application/json"
        return self.client.request(method, path, content=raw, headers=headers)

    def issue(self, acting: int) -> str:
        response = self.call("POST", "/internal/v1/sessions", acting=acting, body={})
        assert response.status_code == 201, response.text
        return response.json()["data"]["session_token"]


def expect(response, status: int, code: str | None = None) -> dict:
    assert response.status_code == status, (response.status_code, response.text)
    body = response.json()
    if code is not None:
        assert body["error"]["code"] == code, body
    return body["data"]



def main() -> None:
    if not os.environ.get("CRM_DATABASE_URL"):
        raise SystemExit("CRM_DATABASE_URL is required")
    if os.environ.get("CRM_TEST_DATABASE") != "1":
        raise SystemExit("Set CRM_TEST_DATABASE=1: the test creates users, keys and sessions")
    crm_db.init_crm_db()
    base = 660_000_000 + os.getpid() % 1_000_000
    customer, stranger, manager = base, base + 1, base + 2
    secret = secrets.token_urlsafe(40)

    original = {
        "crm_service_keys_json": settings.crm_service_keys_json,
        "executor_telegram_ids": settings.executor_telegram_ids,
        "manager_telegram_ids": settings.manager_telegram_ids,
    }
    settings.manager_telegram_ids = str(manager)

    with TestClient(app) as client:
        harness = Harness(client, secret)
        settings.crm_service_keys_json = harness.keys_json()

        # 1. A brand-new user (no role in CRM) selects the customer role.
        expect(harness.call("POST", "/internal/v1/role", acting=customer, body={"role": "customer"}), 200)
        assert store.get_role(customer) == "customer"
        print("OK: role-less user selected the customer role")

        # 2. A stranger may not pick a staff role they do not hold.
        expect(harness.call("POST", "/internal/v1/role", acting=stranger, body={"role": "manager"}),
               403, "role_not_allowed")
        print("OK: staff role is denied to a user without that grant")

        session = harness.issue(customer)

        # 3. Create a draft, then read it back.
        draft = expect(harness.call("POST", "/internal/v1/applications/drafts",
                                    acting=customer, session=session, body={}), 201)
        app_id = draft["id"]
        assert draft["status"] == "draft" and draft["version"] == 0
        print("OK: draft created")

        # 4. Update fields with the correct version.
        updated = expect(harness.call(
            "PATCH", f"/internal/v1/applications/{app_id}/draft", acting=customer, session=session,
            body={"version": 0, "work_type_code": "coursework", "work_type_name": "Курсовая",
                  "topic": "Тема", "description": "Описание", "detailed_form": False},
        ), 200)
        assert updated["version"] == 1 and updated["topic"] == "Тема"
        print("OK: draft updated with version bump")

        # 5. Stale version is rejected with 409.
        expect(harness.call(
            "PATCH", f"/internal/v1/applications/{app_id}/draft", acting=customer, session=session,
            body={"version": 0, "topic": "Новая тема"},
        ), 409, "stale_version")
        print("OK: stale version rejected")

        # 6. Submit and prove idempotent re-submit.
        submitted = expect(harness.call("POST", f"/internal/v1/applications/{app_id}/submit",
                                        acting=customer, session=session, body={}), 200)
        assert submitted["status"] == "awaiting_price"
        replayed = expect(harness.call("POST", f"/internal/v1/applications/{app_id}/submit",
                                       acting=customer, session=session, body={}), 200)
        assert replayed["status"] == "awaiting_price"
        print("OK: submit is idempotent on replay")

        # 6b. Idempotency-Key replays the same response without a second side effect.
        create_key = "draft:create:durable"
        first = harness.call("POST", "/internal/v1/applications/drafts", acting=customer,
                             session=session, body={}, idempotency_key=create_key)
        assert first.status_code == 201, first.text
        replay = harness.call("POST", "/internal/v1/applications/drafts", acting=customer,
                              session=session, body={}, idempotency_key=create_key)
        assert replay.status_code == 201, replay.text
        assert replay.headers.get("X-Idempotent-Replay") == "1"
        assert replay.json() == first.json()
        print("OK: Idempotency-Key replays the same draft")

        # 6c. The same key with different data is a conflict.
        conflict = harness.call("POST", "/internal/v1/applications/drafts", acting=customer,
                                session=session, body={"topic": "другое"}, idempotency_key=create_key)
        assert conflict.status_code == 409, conflict.text
        print("OK: Idempotency-Key conflict on changed data")

        # 7. Another customer cannot read the draft.
        expect(harness.call("POST", "/internal/v1/role", acting=stranger, body={"role": "customer"}), 200)
        expect(harness.call("GET", f"/internal/v1/applications/{app_id}/draft",
                            acting=stranger, session=harness.issue(stranger)),
               403, "object_access_denied")
        print("OK: foreign draft is inaccessible")

    settings.crm_service_keys_json = original["crm_service_keys_json"]
    settings.executor_telegram_ids = original["executor_telegram_ids"]
    settings.manager_telegram_ids = original["manager_telegram_ids"]
    print("OK: customer draft lifecycle")


if __name__ == "__main__":
    main()
