#!/usr/bin/env python3
"""Regression tests for audit hotfixes (CRM-01/02/03/22/26)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import HTTPException
from bot.domain_errors import DomainError, ErrorCode

from bot.crm_validators import telegram_id
from bot.manager_delivery_service import (
    customer_delivery_slots,
    manifest_record_file,
    validate_legacy_delivery_indices,
)
from bot.payment_verify_contract import validate_manager_payment_confirm, validate_manager_payment_reject


def test_telegram_id_accepts_large_manager_ids():
    assert telegram_id(5_123_456_789) == 5_123_456_789
    assert telegram_id(81_234_567_890) == 81_234_567_890
    try:
        telegram_id(True)
        raise AssertionError("bool must be rejected")
    except HTTPException as exc:
        assert exc.status_code == 422


def test_payment_confirm_requires_bank_and_amount():
    class App:
        payment_receipt_version = "abc"
        def amount_due(self):
            return 1200

    app = App()
    assert validate_manager_payment_confirm(
        app, {"receiptVersion": "abc", "actualAmount": 999, "bankConfirmed": True}
    ) == 999
    try:
        validate_manager_payment_confirm(
            app, {"receiptVersion": "abc", "actualAmount": 1200, "bankConfirmed": False}
        )
        raise AssertionError("expected bank confirmation requirement")
    except DomainError as exc:
        assert exc.code == ErrorCode.VALIDATION_ERROR
        pass
    validate_manager_payment_confirm(app, {"receiptVersion": "abc", "actualAmount": 1200, "bankConfirmed": True})


def test_legacy_delivery_requires_approved_reviews():
    submission = {
        "files": [{"file_id": "1"}, {"file_id": "2"}],
        "file_reviews": {"0": {"state": "approved"}, "1": {"state": "omit"}},
    }
    validate_legacy_delivery_indices(submission, [0])
    try:
        validate_legacy_delivery_indices(submission, [1])
        raise AssertionError("omit must be rejected")
    except DomainError as exc:
        assert exc.code == ErrorCode.CONFLICT


def test_delivery_manifest_includes_manager_attachment():
    manifest = {"ids": ["a"], "sent": [], "files": []}
    manifest_record_file(
        manifest,
        "mgr",
        {"file_id": "tg1", "name": "extra.pdf", "kind": "document"},
    )
    submission = {
        "delivery": manifest,
        "files": [{"file_id": "tg0", "name": "work.docx"}],
        "customer_delivered_indices": [0],
    }
    slots = customer_delivery_slots(submission)
    assert len(slots) == 1
    assert slots[0]["name"] == "extra.pdf"


def test_executor_reuse_approved_file():
    from bot.storage import MemoryStore

    st = MemoryStore()
    order_id = "order-reuse"
    st.orders[order_id] = type("O", (), {"id": order_id, "executor_telegram_id": 7, "status": "in_progress", "application_id": "app1"})()
    st.work_submissions.append(
        {
            "id": "sub1",
            "order_id": order_id,
            "version": 1,
            "files": [{"file_id": "f1", "name": "a.docx"}],
            "file_reviews": {"0": {"state": "approved"}, "1": {"state": "fix"}},
        }
    )
    files, err = st._normalize_executor_submission_files(order_id, [{"reuseFromIndex": 0}, {"file_id": "f2", "name": "b.docx"}])
    assert err is None and len(files) == 2
    assert files[0]["file_id"] == "f1"
    bad, err = st._normalize_executor_submission_files(order_id, [{"reuseFromIndex": 1}])
    assert bad is None and err


def test_payment_reject_requires_receipt_version():
    class App:
        payment_receipt_version = "v1"

    app = App()
    validate_manager_payment_reject(app, {"receiptVersion": "v1", "reason": "сумма не совпала"})
    try:
        validate_manager_payment_reject(app, {"receiptVersion": "old", "reason": "x" * 10})
        raise AssertionError("expected version mismatch")
    except DomainError as exc:
        assert exc.code == ErrorCode.CONFLICT
        pass


def test_upload_safety_blocks_exe():
    from bot.upload_safety import assert_upload_allowed

    try:
        assert_upload_allowed("virus.exe")
        raise AssertionError("exe must be blocked")
    except HTTPException as exc:
        assert exc.status_code == 415


def main() -> int:
    test_telegram_id_accepts_large_manager_ids()
    test_payment_confirm_requires_bank_and_amount()
    test_payment_reject_requires_receipt_version()
    test_legacy_delivery_requires_approved_reviews()
    test_delivery_manifest_includes_manager_attachment()
    test_executor_reuse_approved_file()
    test_upload_safety_blocks_exe()
    print("test_crm_audit_fixes: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())