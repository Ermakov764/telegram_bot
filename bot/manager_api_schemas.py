"""Request schemas for manager HTTP endpoints."""

from pydantic import BaseModel, Field


class SendMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    reply_to_msg_id: str | None = Field(default=None, max_length=32)


class PaymentStageIn(BaseModel):
    description: str = Field(min_length=1, max_length=1000)
    amount_rub: int = Field(gt=0, lt=50_000_000)


class QuoteIn(BaseModel):
    price_rub: int = Field(gt=0, lt=50_000_000)
    payment_requisites: str = Field(min_length=3, max_length=2000)
    payment_stages: list[PaymentStageIn] | None = None


class RejectPaymentIn(BaseModel):
    note: str = Field(default="", max_length=500)
    receipt_version: str = ""


class ConfirmPaymentIn(BaseModel):
    receipt_version: str = ""
    actual_amount: int | None = Field(default=None, alias="actualAmount")
    bank_confirmed: bool | None = Field(default=None, alias="bankConfirmed")
    manager_comment: str = Field(default="", alias="managerComment")

    model_config = {"populate_by_name": True}


class DisputeResolveIn(BaseModel):
    decision: str = Field(min_length=5, max_length=2000)


class OrderAdvanceIn(BaseModel):
    action: str = Field(min_length=1, max_length=40)


class OrderDeadlineIn(BaseModel):
    deadline_at: str | None = None


class WorkReviewIn(BaseModel):
    decision: str
    comment: str = Field(default="", max_length=4000)


class WorkDeliveryIn(BaseModel):
    submission_id: str = Field(min_length=1, max_length=80)
    indices: list[int] = Field(min_length=1, max_length=10)


class PayoutConfirmIn(BaseModel):
    version: str = Field(min_length=1, max_length=50)
