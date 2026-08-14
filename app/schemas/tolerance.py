from pydantic import Field

from app.schemas.common import StrictModel

# Millimetres deducted from a raw measurement. Generous bound; 0 is allowed.
ToleranceValue = float


class ToleranceRead(StrictModel):
    door_type: str
    # None = not set for this dimension; that dimension deducts nothing.
    height_tolerance: float | None
    width_tolerance: float | None


class ToleranceCardRead(StrictModel):
    """Every door type present in the project, with its tolerance or blank."""

    project_id: int
    tolerances: list[ToleranceRead]


class ToleranceInput(StrictModel):
    door_type: str = Field(min_length=1, max_length=32)
    height_tolerance: float | None = Field(default=None, ge=0, le=1_000)
    width_tolerance: float | None = Field(default=None, ge=0, le=1_000)


class ToleranceCardUpdate(StrictModel):
    tolerances: list[ToleranceInput] = Field(min_length=1, max_length=200)
