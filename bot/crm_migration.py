"""Explicit, repeatable import of legacy CRM data with read-back verification."""
from copy import deepcopy

from sqlalchemy import select

from bot import crm_db
from bot.crm_repositories import CRMRepository
from bot.domain_models import ApplicationDraft, OrderDraft, WorkTask


def legacy_postgres_payload(db, *, snapshot=False):
    if snapshot:
        row = db.get(crm_db.StoreSnapshotRow, "commercial_v1")
        if row is None:
            raise ValueError("PostgreSQL CRM snapshot is missing")
        return deepcopy(row.payload)
    payload = {
        key: [deepcopy(row.body) for row in db.scalars(select(model))]
        for key, model in (("applications", crm_db.ApplicationEntity),
                           ("orders", crm_db.OrderEntity), ("work_tasks", crm_db.WorkTaskEntity))
    }
    payload.update({row.key: deepcopy(row.payload) for row in db.scalars(select(crm_db.StoreAuxRow))})
    if not any(payload.values()):
        raise ValueError("Legacy PostgreSQL CRM is empty; provide an explicit JSON source")
    return payload


def validate_payload(payload):
    from bot.crm_entities import AUX_KEYS

    unknown = set(payload) - set(AUX_KEYS) - {"applications", "orders", "work_tasks"}
    if unknown:
        raise ValueError(f"Unknown CRM collections require a migration mapping: {sorted(unknown)}")
    for key, model in (("applications", ApplicationDraft), ("orders", OrderDraft), ("work_tasks", WorkTask)):
        for row in payload.get(key, []):
            unknown = set(row) - set(model.__dataclass_fields__)
            if unknown:
                raise ValueError(f"Unknown fields in {key}/{row.get('id')}: {sorted(unknown)}")
            model(**row)


def import_and_verify(db, payload):
    validate_payload(payload)
    payload = deepcopy(payload)
    for key in ("applications", "orders", "work_tasks", "manager_inbox", "executor_messages"):
        payload.setdefault(key, [])
    payload.setdefault("customer_inbox", {})
    repository = CRMRepository(db)
    imported = repository.import_payload(payload)
    if imported:
        restored = repository.load()
        for key, original in payload.items():
            actual = restored.get(key)
            if key in {"applications", "orders", "work_tasks"}:
                # Missing empty stage lists and row order have no semantic meaning.
                def normalize(rows):
                    return {row["id"]: {k: v for k, v in row.items()
                                        if k not in {"payment_stages", "payment_schedule"} or v}
                            for row in rows}
                actual, original = normalize(actual), normalize(original)
            if actual != original:
                raise RuntimeError(f"CRM migration verification failed for {key}")
        from bot.storage import CRMState
        from bot.crm_financial_registry import synchronize

        state = CRMState()
        state._load_core(payload)
        state._load_admin(payload)
        state._load_executor_owner(payload)
        state._load_audit(payload)
        synchronize(db, state)
        from bot.owner_events import persist_event
        from bot.crm_transactions import bind_session

        with bind_session(db):
            for event in payload.get("owner_events", []):
                persist_event(event)
            for app in payload["applications"]:
                for event in app.get("manager_panel", {}).get("outbox", []):
                    crm_db.enqueue_outbox(app["id"], event)
    return {"imported": imported, "verified": True,
            "counts": {key: len(payload[key]) for key in ("applications", "orders", "work_tasks")},
            "source_digest": repository.revision().source_digest}
