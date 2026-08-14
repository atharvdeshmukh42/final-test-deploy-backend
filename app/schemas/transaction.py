from datetime import datetime
from typing import Literal

from app.domain.enums import ReviewStatus
from app.schemas.common import StrictModel


class TransactionEntry(StrictModel):
    """One line in a project's Transaction view — a material dispatch, a
    still-open material request, a payment, or an expense, all folded into
    the same shape so the feed reads as one timeline instead of three."""

    kind: Literal["dispatch", "material_request", "return", "payment", "expense"]
    title: str
    detail: str | None
    amount_paise: int | None
    status: ReviewStatus | None
    actor_label: str | None
    occurred_at: datetime


class ProjectTransactionFeed(StrictModel):
    project_id: int
    entries: list[TransactionEntry]
