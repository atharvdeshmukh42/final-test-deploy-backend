from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class StrictModel(BaseModel):
    """Base for request bodies: unknown keys are rejected rather than ignored."""

    model_config = ConfigDict(extra="forbid")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MessageResponse(BaseModel):
    message: str


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    skip: int
    limit: int


class RowWarningOut(BaseModel):
    row_index: int
    reason: str


class ImportSummary(BaseModel):
    report: str
    floors_created: int = 0
    flats_created: int = 0
    items_created: int = 0
    items_updated: int = 0
    rows_processed: int = 0
    rows_skipped: int = 0
    warnings: list[RowWarningOut] = []
