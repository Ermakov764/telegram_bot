"""Validated input schemas for administrative endpoints."""

from pydantic import BaseModel, Field


class AssignIn(BaseModel):
    manager_id: int = Field(ge=1)
    reason: str = Field(default="Назначение администратором", max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)


class NoticeReadIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=500)


class BulkPlanItem(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    manager_id: int = Field(ge=1)
    expected_version: int = Field(ge=1)
    expected_manager_id: int | None = Field(..., ge=1)


class BulkTransferIn(BaseModel):
    items: list[BulkPlanItem] = Field(min_length=1, max_length=50)
    reason: str = Field(min_length=1, max_length=1000)
    reconcile_ack: bool = False


class IssueUpdateIn(BaseModel):
    state: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=2000)


class AnnounceIn(BaseModel):
    manager_ids: list[int] = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=2000)


class ReconcileIn(BaseModel):
    row: str = Field(min_length=1, max_length=80)


class MacroIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=4000)
    role: str = Field(pattern="^(customer|executor)$")


class DisputeIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=2000)
    row: str = Field(default="", max_length=80)


class EscalateIn(BaseModel):
    text: str = Field(default="", max_length=2000)


class ExecutorMetaIn(BaseModel):
    special: str = Field(default="", max_length=200)
    work_limit: int = Field(default=0, ge=0, le=99)
    competence: int = Field(default=3, ge=1, le=5)
    rating: float = Field(default=3.0, ge=1.0, le=5.0)
    disciplines: list[str] = Field(default_factory=list, max_length=100)
    paused: bool = False


class PayoutAdjustmentIn(BaseModel):
    kind: str = Field(pattern="^(checks|penalties|paid_edits|bonuses|compensations|adjustment)$")
    amount_kopecks: int = Field(ge=-100_000_000, le=100_000_000)
    reason: str = Field(min_length=3, max_length=1000)
    payout_id: str | None = Field(default=None, max_length=64)


class PayoutStatusIn(BaseModel):
    status: str = Field(
        pattern="^(pending_manager_review|approved_by_admin|ready_for_payment|rejected|cancelled|correction_required)$"
    )
    reason: str = Field(default="", max_length=1000)


class ExecutorInviteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    bound_id: int = Field(gt=0, lt=2**63)
    ttl_hours: int = Field(default=2, ge=2, le=2)
    note: str = Field(default="", max_length=500)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ExternalMsgIn(BaseModel):
    role: str = Field(pattern="^(customer|executor)$")
    text: str = Field(min_length=1, max_length=4000)


class OwnerThreadIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    row: str = Field(default="", max_length=80)


class FinanceNoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class SettingsIn(BaseModel):
    categories: list[str] = Field(default_factory=list, max_length=50)
    reasons: list[str] = Field(default_factory=list, max_length=50)
    tariffs: list[dict] = Field(default_factory=list, max_length=20)
    threshold: int = Field(default=30, ge=1, le=1440)
    bot_welcome: str = Field(default="", max_length=2000)
    parameters: dict[str, int] = Field(default_factory=dict)
    expected_version: int | None = Field(default=None, ge=0)
    reason: str = Field(default="Рабочие настройки", max_length=500)


class SettingsPatchIn(BaseModel):
    value: int
    reason: str = Field(default="Изменение параметра", max_length=500)
