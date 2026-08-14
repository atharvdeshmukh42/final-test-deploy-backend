from datetime import date, datetime

from pydantic import Field

from app.domain.enums import (
    CostBearer,
    ItemKind,
    ReplacementFix,
    ReplacementReason,
    ReplacementState,
)
from app.schemas.common import ORMModel, StrictModel


class ReplacementCreate(StrictModel):
    """What site staff report. Only `reason` is always required — the target
    opening is required for the two "fitted at another opening" reasons and
    ignored otherwise (the service enforces that pairing, not this schema, so
    the one error message can explain both directions at once)."""

    reason: ReplacementReason
    qty: int = Field(default=1, gt=0, le=999)
    # The other opening involved, for FITTED_ELSEWHERE / FITTED_FROM_ELSEWHERE.
    target_item_kind: ItemKind | None = None
    target_item_id: int | None = None
    note: str | None = Field(default=None, max_length=500)


class ReplacementReview(StrictModel):
    decision: bool  # True = accept, False = reject
    fix: ReplacementFix | None = None
    cost_bearer: CostBearer | None = None
    note: str | None = Field(default=None, max_length=300)


class ReplacementRead(ORMModel):
    id: int
    project_id: int
    item_kind: str
    item_id: int
    item_label: str | None
    reason: ReplacementReason
    qty: int
    target_item_kind: str | None
    target_item_id: int | None
    target_item_label: str | None
    photo_path: str | None
    note: str | None
    state: ReplacementState
    fix: ReplacementFix | None
    cost_bearer: CostBearer | None
    reported_by_label: str | None
    reviewed_by_label: str | None
    reviewed_at: datetime | None
    review_note: str | None
    resent_on: date | None
    closed_at: datetime | None
    created_at: datetime


class AddItemOnSiteCreate(StrictModel):
    """An opening found on site that isn't in the imported building plan —
    e.g. the builder added a door after the plan was drawn. Creates the
    item directly in the Installation phase, tagged `added_on_site`."""

    kind: ItemKind
    type_code: str = Field(min_length=1, max_length=40)
    height: float | None = Field(default=None, gt=0, le=10_000)
    width: float | None = Field(default=None, gt=0, le=10_000)
    wall_width: float | None = Field(default=None, gt=0, le=10_000)
    unit: str = "mm"
