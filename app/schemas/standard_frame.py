from pydantic import Field

from app.schemas.common import StrictModel


class StandardFrameRead(StrictModel):
    frame_type: str
    is_enabled: bool
    # None = no standard wall width set for this type yet.
    wall_width: float | None


class StandardFrameCardRead(StrictModel):
    """Every frame type present in the project, with its standard setting or blank."""

    project_id: int
    standard_frames: list[StandardFrameRead]


class StandardFrameInput(StrictModel):
    frame_type: str = Field(min_length=1, max_length=32)
    is_enabled: bool = False
    wall_width: float | None = Field(default=None, gt=0, le=10_000)


class StandardFrameCardUpdate(StrictModel):
    standard_frames: list[StandardFrameInput] = Field(min_length=1, max_length=200)
