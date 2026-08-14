from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.domain.enums import ReviewStatus
from app.schemas.common import ORMModel, StrictModel


class ExpenseCreate(StrictModel):
    # Whole, positive paise. Upper bound guards against a typo of many crores.
    amount_paise: int = Field(gt=0, le=10_000_000_000)
    reason: str = Field(min_length=1, max_length=300)
    # Defaults to today (set server-side) when omitted.
    spent_on: date | None = None


class ExpenseReview(StrictModel):
    decision: Literal["accepted", "rejected"]
    note: str | None = Field(default=None, max_length=300)


class ExpenseRead(ORMModel):
    id: int
    project_id: int
    amount_paise: int
    reason: str
    spent_on: date
    status: ReviewStatus
    requested_by_label: str | None
    reviewed_by_label: str | None
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime
