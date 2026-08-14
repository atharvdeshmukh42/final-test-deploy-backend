from datetime import datetime
from typing import Literal

from pydantic import Field

from app.domain.enums import ItemKind, ReviewStatus, StoreItemKind
from app.schemas.common import ORMModel, StrictModel


class StoreItemRead(ORMModel):
    id: int
    project_id: int
    name: str
    specification: str | None
    brand: str | None
    kind: StoreItemKind
    image_path: str | None


class StoreItemCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    specification: str | None = Field(default=None, max_length=300)
    brand: str | None = Field(default=None, max_length=120)
    kind: StoreItemKind


class StoreItemUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    specification: str | None = Field(default=None, max_length=300)
    brand: str | None = Field(default=None, max_length=120)
    kind: StoreItemKind | None = None


class DispatchLineInput(StrictModel):
    store_item_id: int
    quantity: int = Field(ge=1, le=1_000_000)


class DispatchCreate(StrictModel):
    note: str | None = Field(default=None, max_length=500)
    lines: list[DispatchLineInput] = Field(min_length=1, max_length=100)


class DispatchLineRead(StrictModel):
    id: int
    store_item_id: int
    item_name: str
    item_kind: StoreItemKind
    quantity: int
    # Sum of everything returned against this line — 0 if none.
    returned_quantity: int


class DispatchRead(StrictModel):
    id: int
    project_id: int
    note: str | None
    dispatched_by: str | None
    created_at: datetime
    lines: list[DispatchLineRead]


class DispatchReturnCreate(StrictModel):
    quantity: int = Field(ge=1, le=1_000_000)
    note: str | None = Field(default=None, max_length=500)


class DispatchReturnEntry(StrictModel):
    """One returned-material record, project-wide — used by the Transaction
    view feed."""

    item_name: str
    quantity: int
    note: str | None
    returned_by_label: str | None
    created_at: datetime


class UtilizationLineInput(StrictModel):
    item_kind: ItemKind
    type_code: str = Field(min_length=1, max_length=32)
    store_item_id: int
    # 0 clears the line — this material isn't used on this type.
    qty_per_unit: int = Field(ge=0, le=1000)


class UtilizationUpdate(StrictModel):
    lines: list[UtilizationLineInput] = Field(max_length=500)


class UtilizationEntryRead(StrictModel):
    store_item_id: int
    item_name: str
    qty_per_unit: int


class UtilizationRowRead(StrictModel):
    item_kind: ItemKind
    type_code: str
    entries: list[UtilizationEntryRead]


class UtilizationCardRead(StrictModel):
    project_id: int
    rows: list[UtilizationRowRead]
    # Material-kind catalog items, for the "+ material" picker. Consumables
    # never appear here — they aren't tracked per door/frame.
    materials: list[StoreItemRead]


class StockRow(StrictModel):
    store_item_id: int
    item_name: str
    brand: str | None
    kind: StoreItemKind
    dispatched_qty: int
    # None for consumables: sent and used in bulk, never estimated per unit.
    estimated_used_qty: int | None
    remaining_qty: int | None


class StoreSummary(StrictModel):
    project_id: int
    total_dispatched: int
    total_estimated_used: int
    total_remaining: int
    stock: list[StockRow]
    dispatches: list[DispatchRead]


class MaterialRequirementRow(StrictModel):
    """One tracked material's whole-project need: the full BOM total (every
    door/frame of a type, regardless of status) versus what's been sent."""

    store_item_id: int
    item_name: str
    brand: str | None
    required_qty: int
    dispatched_qty: int
    # required - dispatched; negative means more was sent than the BOM calls for.
    pending_qty: int


class MaterialRequirementSummary(StrictModel):
    project_id: int
    total_required: int
    total_dispatched: int
    total_pending: int
    rows: list[MaterialRequirementRow]


# --- material requests (site-staff requests, store dispatches) ----------------


class StoreRequestLineInput(StrictModel):
    store_item_id: int
    quantity: int = Field(ge=1, le=1_000_000)


class StoreRequestCreate(StrictModel):
    note: str | None = Field(default=None, max_length=500)
    lines: list[StoreRequestLineInput] = Field(min_length=1, max_length=100)


class StoreRequestReview(StrictModel):
    decision: Literal["accepted", "rejected"]
    note: str | None = Field(default=None, max_length=500)


class StoreRequestLineRead(StrictModel):
    store_item_id: int
    item_name: str
    item_kind: StoreItemKind
    quantity: int


class StoreProjectSummary(StrictModel):
    """One row of the Store landing page: every project, at a glance."""

    project_id: int
    project_name: str | None
    pending_request_count: int
    last_dispatch_at: datetime | None


class StoreRequestRead(StrictModel):
    id: int
    project_id: int
    note: str | None
    status: ReviewStatus
    requested_by_label: str | None
    reviewed_by_label: str | None
    reviewed_at: datetime | None
    review_note: str | None
    dispatch_id: int | None
    created_at: datetime
    lines: list[StoreRequestLineRead]
