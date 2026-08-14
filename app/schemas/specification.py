from pydantic import Field

from app.schemas.common import StrictModel


class DoorSpecRead(StrictModel):
    id: int
    label: str
    thickness: str | None = None
    wood: str | None = None
    grade: str | None = None
    lipping: str | None = None
    door_design: str | None = None
    design_front: str | None = None
    design_back: str | None = None
    total_qty: int | None = None
    laminate_no_company: str | None = None
    rate_paise: int | None = None
    door_type: str | None = None


class DoorSpecInput(StrictModel):
    id: int | None = None
    label: str = Field(min_length=1, max_length=60)
    thickness: str | None = Field(default=None, max_length=64)
    wood: str | None = Field(default=None, max_length=64)
    grade: str | None = Field(default=None, max_length=32)
    lipping: str | None = Field(default=None, max_length=8)
    door_design: str | None = Field(default=None, max_length=32)
    design_front: str | None = Field(default=None, max_length=120)
    design_back: str | None = Field(default=None, max_length=120)
    total_qty: int | None = Field(default=None, ge=0, le=100_000)
    laminate_no_company: str | None = Field(default=None, max_length=200)
    rate_paise: int | None = Field(default=None, ge=0, le=100_000_000)
    door_type: str | None = Field(default=None, max_length=32)


class FrameSpecRead(StrictModel):
    id: int
    label: str
    frame_type: str | None = None
    frame_style: str | None = None
    wall_thickness: str | None = None
    frame_thickness: str | None = None
    laminate_selection: str | None = None
    dati_check: str | None = None
    cover_molding: str | None = None
    rubber_seal_gasket: str | None = None
    jamb_1_mm: float | None = None
    jamb_2_mm: float | None = None
    freight_by: str | None = None
    additional_specifications: str | None = None


class FrameSpecInput(StrictModel):
    id: int | None = None
    label: str = Field(min_length=1, max_length=60)
    frame_type: str | None = Field(default=None, max_length=64)
    frame_style: str | None = Field(default=None, max_length=16)
    wall_thickness: str | None = Field(default=None, max_length=64)
    frame_thickness: str | None = Field(default=None, max_length=64)
    laminate_selection: str | None = Field(default=None, max_length=200)
    dati_check: str | None = Field(default=None, max_length=64)
    cover_molding: str | None = Field(default=None, max_length=120)
    rubber_seal_gasket: str | None = Field(default=None, max_length=32)
    jamb_1_mm: float | None = Field(default=None, ge=0, le=1_000)
    jamb_2_mm: float | None = Field(default=None, ge=0, le=1_000)
    freight_by: str | None = Field(default=None, max_length=16)
    additional_specifications: str | None = Field(default=None, max_length=2000)


class SpecificationCardRead(StrictModel):
    project_id: int
    door_specs: list[DoorSpecRead]
    frame_specs: list[FrameSpecRead]


class SpecificationCardUpdate(StrictModel):
    door_specs: list[DoorSpecInput] = Field(default_factory=list, max_length=50)
    frame_specs: list[FrameSpecInput] = Field(default_factory=list, max_length=50)
