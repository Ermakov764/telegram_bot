"""Versioned records shared by notification, audit and analytics writers.

Persisted records without schema_version use version 1. Fields remain compatible
with existing JSON/SQL readers and audit hashes are computed after versioning.
"""
from typing import Any, NotRequired, TypedDict

EVENT_SCHEMA_VERSION = 1


class PersistedEvent(TypedDict):
    id: str
    schema_version: NotRequired[int]


class AuditEvent(PersistedEvent):
    action: str
    entity_type: str
    entity_id: str
    actor_id: str
    actor_role: str
    old_value: Any
    new_value: Any
    created_at: str
    hash: str
    previous_hash: str


class StatusEvent(PersistedEvent):
    entity_type: str
    entity_id: str
    old_status: str
    new_status: str
    created_at: str


class TaskEvent(PersistedEvent):
    task_id: str
    event: str
    actor_id: str
    payload: dict
    created_at: str


class ManagerNotification(PersistedEvent):
    application_id: str
    key: str
    text: str
    file_id: str | None
    content_kind: str
    keyboard: str
    sent_to: list[int]
    created_at: str
