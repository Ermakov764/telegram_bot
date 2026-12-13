"""Request schemas for the versioned API contract."""
from typing import Any

from pydantic import BaseModel, Field


class ApplicationCreateIn(BaseModel):
    work_type_code: str = Field(default="coursework", max_length=50)
    work_type_name: str = Field(default="", max_length=300)
    topic: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=12000)
    discipline: str = Field(default="", max_length=200)
    parts_count: int = Field(default=0, ge=0, le=30)


class QuoteRequestIn(BaseModel):
    price_rub: int | None = Field(default=None, gt=0, le=50_000_000)
    service_fee_rub: int = Field(default=0, ge=0)
    executor_payout_rub: int = Field(default=0, ge=0)
    payment_requisites: str = Field(default="", max_length=2000)
    schedule_mode: str = Field(default="auto", pattern="^(auto|single|fifty_fifty|custom)$")
    payments: list[dict[str, Any]] | None = None
    require_acceptance: bool = True
    tariff_code: str = ""


class AcceptIn(BaseModel):
    accepted: bool = True


class ScheduleIn(BaseModel):
    payments: list[dict[str, Any]] = Field(min_length=1, max_length=30)


class PaymentConfirmIn(BaseModel):
    bank_message_id: str = ""
    confirmed_amount: int = Field(gt=0)
    manager_comment: str = Field(default="", max_length=2000)


class PaymentRejectIn(BaseModel):
    reason_code: str = Field(default="NOT_FOUND", max_length=100)
    comment: str = Field(default="", max_length=2000)


class TransitionIn(BaseModel):
    action: str = Field(min_length=1, max_length=100)
    comment: str = Field(default="", max_length=2000)


class OfferRejectIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class DeliverablesIn(BaseModel):
    file_ids: list[str] = Field(min_length=1, max_length=10)
    executor_comment: str = Field(default="", max_length=2000)


class QualityCheckIn(BaseModel):
    decision: str = Field(pattern="^(accepted|revision_required)$")
    comment: str = Field(default="", max_length=4000)
    file_ids: list[str] = Field(default_factory=list, max_length=10)


class PayoutAdjustmentApiIn(BaseModel):
    kind: str = Field(pattern="^(checks|penalties|paid_edits|bonuses|compensations|adjustment)$")
    amount_rub: float
    reason: str = Field(min_length=3, max_length=1000)


class SettingIn(BaseModel):
    value: int


class RoleIn(BaseModel):
    role: str = Field(pattern="^(customer|executor|manager|administrator|superuser)$")


class UserStatusIn(BaseModel):
    status: str = Field(pattern="^(active|paused)$")
    reason: str = Field(default="", max_length=1000)


class ApplicationFileIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content_type: str = Field(default="application/octet-stream", max_length=200)
    size_bytes: int = Field(ge=1, le=50_000_000)


class ReportPaidIn(BaseModel):
    receipt_file_id: str = Field(min_length=1, max_length=200)
    comment: str = Field(default="", max_length=1000)
    payment_stage: int | None = Field(default=None, ge=0, le=30)


class RevisionIn(BaseModel):
    revision_type: str = Field(pattern="^(defect|paid_edit)$")
    description: str = Field(min_length=1, max_length=4000)
    deadline: str = Field(default="", max_length=100)


class PayoutCreateIn(BaseModel):
    executor_id: int
    order_id: str = Field(min_length=1, max_length=100)
    amount: int = Field(gt=0)
    currency: str = Field(default="RUB", max_length=3)
    reason: str = Field(default="", max_length=1000)


class PayoutConfirmIn(BaseModel):
    payment_reference: str = Field(default="", max_length=200)
    comment: str = Field(default="", max_length=2000)
