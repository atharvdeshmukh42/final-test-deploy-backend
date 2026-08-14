from pydantic import Field

from app.schemas.common import ORMModel, StrictModel
from app.schemas.item import Measurement


class MortiseLockTypeRead(ORMModel):
    id: int
    project_id: int
    name: str
    height_from_bottom: float
    width_from_side: float
    lock_height: float
    lock_thickness: float
    lock_width: float
    lock_inner_thickness: float


class MortiseLockTypeCreate(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    height_from_bottom: Measurement
    width_from_side: Measurement
    lock_height: Measurement
    lock_thickness: Measurement
    lock_width: Measurement
    lock_inner_thickness: Measurement


class MortiseLockTypeUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    height_from_bottom: Measurement | None = None
    width_from_side: Measurement | None = None
    lock_height: Measurement | None = None
    lock_thickness: Measurement | None = None
    lock_width: Measurement | None = None
    lock_inner_thickness: Measurement | None = None
