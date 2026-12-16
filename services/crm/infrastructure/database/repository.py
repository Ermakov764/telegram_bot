"""CRM row repositories. The caller owns commit, rollback and transaction locks."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

from sqlalchemy import select

from bot import crm_db
from bot.crm_core_models import CRMRevision, ConversationRecord, FinancialOperation, FinancialPosting, StageRecord
from bot.crm_entities import AUX_KEYS, _sync_entities, _upsert_entities
from bot.crm_conversations import COLLECTIONS
from bot.domain_errors import DomainError, ErrorCode


class FinancialLedger:
    def __init__(self, db):
        self.db = db

    def post(self, *, source_key, operation_type, debit, credit, amount_kopecks,
             occurred_at, party_id=None, application_id=None, details=None):
        if not isinstance(amount_kopecks, int) or amount_kopecks <= 0 or debit == credit:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Некорректная финансовая проводка")
        body = {"debit": debit, "credit": credit, "amount_kopecks": amount_kopecks,
                "details": deepcopy(details or {})}
        existing = self.db.scalar(select(FinancialOperation).where(FinancialOperation.source_key == source_key))
        if existing:
            if (existing.body != body or existing.operation_type != operation_type
                    or existing.party_id != (str(party_id) if party_id is not None else None)
                    or existing.application_id != application_id or existing.occurred_at != occurred_at):
                raise DomainError(ErrorCode.CONFLICT, "Финансовая операция уже записана с другими параметрами")
            return existing.id
        operation = FinancialOperation(
            id=uuid4().hex, source_key=source_key, operation_type=operation_type,
            party_id=str(party_id) if party_id is not None else None,
            application_id=application_id, occurred_at=occurred_at, body=body,
        )
        self.db.add(operation)
        self.db.flush()
        for side, account in (("debit", debit), ("credit", credit)):
            self.db.add(FinancialPosting(operation_id=operation.id, side=side,
                                         account=account, amount_kopecks=amount_kopecks))
        self.db.flush()
        return operation.id


class CRMRepository:
    """Normalized applications, orders, tasks, stages, conversations and auxiliary state."""
    def __init__(self, db):
        self.db = db
        self._saved_payload = None
        self.changed = False

    def revision(self):
        return self.db.get(CRMRevision, "primary")

    def load(self, *, include_conversations=True, scope=None):
        if self.revision() is None:
            raise RuntimeError("CRM migration is required before starting the application")
        if scope is None:
            payload = {
                key: [deepcopy(row.body) for row in self.db.scalars(select(model)).all()]
                for key, model in (("applications", crm_db.ApplicationEntity),
                                   ("orders", crm_db.OrderEntity), ("work_tasks", crm_db.WorkTaskEntity))
            }
            stage_scope = None
        else:
            app_ids = set(scope)
            applications = [deepcopy(row.body) for row in self.db.scalars(
                select(crm_db.ApplicationEntity).where(crm_db.ApplicationEntity.id.in_(app_ids))).all()]
            orders = [deepcopy(row.body) for row in self.db.scalars(
                select(crm_db.OrderEntity).where(crm_db.OrderEntity.application_id.in_(app_ids))).all()]
            related = app_ids | {row["id"] for row in orders}
            work_tasks = [deepcopy(row.body) for row in self.db.scalars(
                select(crm_db.WorkTaskEntity).where(crm_db.WorkTaskEntity.entity_id.in_(related))).all()]
            payload = {"applications": applications, "orders": orders, "work_tasks": work_tasks}
            stage_scope = app_ids
        payload.update({row.key: deepcopy(row.payload) for row in self.db.scalars(select(crm_db.StoreAuxRow).where(
            crm_db.StoreAuxRow.key.not_in(COLLECTIONS))).all()})
        apps = {app["id"]: app for app in payload["applications"]}
        for app in apps.values():
            app["payment_stages"] = []
            app["payment_schedule"] = []
        stage_query = select(StageRecord).order_by(StageRecord.position)
        if stage_scope is not None:
            stage_query = stage_query.where(StageRecord.application_id.in_(stage_scope))
        for row in self.db.scalars(stage_query).all():
            apps[row.application_id].setdefault(row.collection, []).append(deepcopy(row.body))
        for key in COLLECTIONS:
            payload.pop(key, None)
            if include_conversations:
                payload[key] = self.load_conversation(key)
        self._saved_payload = deepcopy(payload)
        return payload

    def load_conversation(self, collection):
        if collection not in COLLECTIONS:
            raise ValueError("Unknown conversation collection")
        payload = {} if collection == "customer_inbox" else []
        rows = self.db.scalars(select(ConversationRecord).where(
            ConversationRecord.collection == collection,
        ).order_by(ConversationRecord.position))
        for row in rows:
            target = payload.setdefault(row.scope, []) if collection == "customer_inbox" else payload
            target.append(deepcopy(row.body))
        if self._saved_payload is not None:
            self._saved_payload[collection] = deepcopy(payload)
        return payload

    def save(self, payload, *, scope=None):
        # Compare the JSON representation stored by SQL, including string object keys.
        payload = json.loads(json.dumps(payload, ensure_ascii=False))
        if self._saved_payload == payload:
            return False
        original = deepcopy(payload)
        payload = deepcopy(payload)
        for collection in ("applications", "orders", "work_tasks"):
            records = payload.get(collection, [])
            identifiers = [row.get("id") for row in records]
            if any(not identifier for identifier in identifiers) or len(set(identifiers)) != len(identifiers):
                raise DomainError(ErrorCode.CONFLICT, f"Некорректные идентификаторы {collection}")
        self._save_stages(payload["applications"], scope=scope)
        self._save_conversations(payload)
        now = datetime.now(timezone.utc)
        sync = _sync_entities if scope is None else _upsert_entities
        for key, model, identity, default in (
            ("applications", crm_db.ApplicationEntity, "customer_telegram_id", 0),
            ("orders", crm_db.OrderEntity, "application_id", ""),
            ("work_tasks", crm_db.WorkTaskEntity, "entity_id", ""),
        ):
            sync(self.db, model, payload.get(key, []), now,
                 identity_field=identity, identity_default=default, default_status="")
        self.db.flush()
        auxiliary = {row.key: row for row in self.db.scalars(select(crm_db.StoreAuxRow).where(
            crm_db.StoreAuxRow.key.in_(set(payload) & set(AUX_KEYS)))).all()}
        for key in AUX_KEYS:
            if key not in payload:
                continue
            row = auxiliary.get(key)
            if row is None:
                self.db.add(crm_db.StoreAuxRow(key=key, payload=payload[key], updated_at=now))
            elif row.payload != payload[key]:
                row.payload, row.updated_at = payload[key], now
        self.flush_stages()
        self._saved_payload = original
        self.changed = True
        return True

    def _save_stages(self, applications, *, scope=None):
        wanted = {}
        for app in applications:
            for collection in ("payment_stages", "payment_schedule"):
                for position, stage in enumerate(app.pop(collection, []) or []):
                    wanted[(app["id"], collection, position)] = stage
        query = select(StageRecord)
        if scope is not None:
            query = query.where(StageRecord.application_id.in_(scope))
        existing = {(row.application_id, row.collection, row.position): row
                    for row in self.db.scalars(query).all()}
        for key, row in existing.items():
            if key not in wanted:
                self.db.delete(row)
        self.db.flush()
        # Insert after application rows have been flushed, including new applications.
        self._pending_stages = (wanted, existing)

    def flush_stages(self):
        wanted, existing = self._pending_stages
        for key, stage in wanted.items():
            row = existing.get(key)
            if row is None:
                self.db.add(StageRecord(application_id=key[0], collection=key[1], position=key[2],
                                        status=str(stage.get("status") or ""), body=stage))
            elif row.body != stage:
                row.body, row.status = stage, str(stage.get("status") or "")
        self.db.flush()

    def _save_conversations(self, payload):
        collections = [key for key in COLLECTIONS if key in payload]
        if not collections:
            return
        wanted = {}
        for collection in collections:
            raw = payload.pop(collection, {} if collection == "customer_inbox" else [])
            groups = raw.items() if isinstance(raw, dict) else [("", raw)]
            for scope, messages in groups:
                for position, message in enumerate(messages):
                    identifier = str(message.get("msg_id") or message.get("id") or f"legacy:{position}")
                    key = (collection, str(scope), identifier)
                    if key in wanted:
                        raise DomainError(ErrorCode.CONFLICT, "Повторяющийся идентификатор сообщения")
                    wanted[key] = (position, message)
        existing = {(row.collection, row.scope, row.message_id): row
                    for row in self.db.scalars(select(ConversationRecord).where(
                        ConversationRecord.collection.in_(collections))).all()}
        for key, row in existing.items():
            if key not in wanted:
                self.db.delete(row)
        for key, (position, body) in wanted.items():
            row = existing.get(key)
            if row is None:
                self.db.add(ConversationRecord(collection=key[0], scope=key[1], message_id=key[2],
                                                position=position, body=body))
            elif row.body != body or row.position != position:
                row.body, row.position = body, position

    def import_payload(self, payload):
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        previous = self.revision()
        if previous:
            if previous.source_digest != digest:
                raise DomainError(ErrorCode.CONFLICT, "CRM уже импортирована из другого состояния")
            return False
        self.save(payload)
        self.db.add(CRMRevision(id="primary", version=1, imported_at=datetime.now(timezone.utc),
                                source_digest=digest))
        self.db.flush()
        return True
