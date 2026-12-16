"""Domain isolation, error projections, status values and event compatibility."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.crm.modules.orders import service as order_service
from bot.domain_errors import DomainError, ErrorCode
from bot.domain_statuses import ApplicationStatus, OrderStatus, TERMINAL_STATUSES

assert "aiogram" not in sys.modules
assert "fastapi" not in sys.modules


async def main():
    from starlette.requests import Request
    from bot.api_errors import domain_error_response, call_domain
    from fastapi import HTTPException
    from bot.audit import record_audit, verify_audit_chain, _row_hash, record_status_change
    from bot.event_contracts import EVENT_SCHEMA_VERSION
    from bot.domain_models import OrderDraft

    st = SimpleNamespace(orders={}, find_order_by_id_prefix=Mock(return_value=None))
    try:
        order_service.actionable_order(st, "missing", 1)
    except DomainError as error:
        assert error.code == ErrorCode.NOT_FOUND
    else:
        raise AssertionError("Missing order accepted")
    for code in ErrorCode:
        error = DomainError(code, "Example")
        expected_status = None
        for path in ("/api/v1/orders", "/api/manager/orders"):
            request = Request({"type": "http", "path": path, "headers": []})
            response = await domain_error_response(request, error)
            payload = json.loads(response.body)
            if path.startswith("/api/v1"):
                assert payload["error"] == {"code": code, "message": "Example"}
                expected_status = response.status_code
            else:
                assert payload == {"detail": "Example"}
                assert response.status_code == expected_status
        def fail():
            raise error
        try:
            call_domain(fail)
        except HTTPException as converted:
            assert converted.status_code == expected_status
            assert converted.detail == "Example"
    assert ApplicationStatus.DRAFT == "draft"
    assert OrderStatus.CLOSED in TERMINAL_STATUSES
    assert json.dumps({"status": OrderStatus.IN_PROGRESS}) == '{"status": "in_progress"}'
    order = OrderDraft(id="order", application_id="app", customer_telegram_id=1)
    st.orders[order.id] = order
    st.manager_may_act_on_order = Mock(return_value=(True, ""))
    st.save = Mock()
    order_service.set_deadline(st, "order", 2, "2027-01-01T12:00:00+03:00")
    assert order.deadline_at == "2027-01-01T09:00:00+00:00"
    st.save.assert_called_once()
    audit_store = SimpleNamespace(audit_log=[], status_history=[])
    legacy = {"id": "legacy", "action": "test", "previous_hash": ""}
    legacy["hash"] = _row_hash(legacy, "")
    audit_store.audit_log.append(legacy)
    row = record_audit(audit_store, action="test", entity_type="order", entity_id="order")
    assert row["schema_version"] == EVENT_SCHEMA_VERSION
    assert verify_audit_chain(audit_store)[0]
    record_status_change(audit_store, entity_type="order", entity_id="order", old_status="in_progress", new_status="closed")
    assert audit_store.status_history[0]["schema_version"] == EVENT_SCHEMA_VERSION
    assert verify_audit_chain(audit_store)[0]
    print("PASS domain isolation, error adapters, status serialization and legacy audit chain")


if __name__ == "__main__":
    asyncio.run(main())
