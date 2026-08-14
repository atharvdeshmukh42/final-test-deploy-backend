from datetime import date, datetime

from pydantic import Field

from app.schemas.common import ORMModel, StrictModel


class PaymentInput(StrictModel):
    project_id: int
    # Whole, positive paise. Upper bound guards against a typo of many crores.
    amount_paise: int = Field(gt=0, le=10_000_000_000)
    # Defaults to today (set server-side) when omitted.
    paid_on: date | None = None
    note: str | None = Field(default=None, max_length=500)


class ContractorPaymentRead(ORMModel):
    id: int
    project_id: int
    amount_paise: int
    paid_on: date
    note: str | None
    created_at: datetime
