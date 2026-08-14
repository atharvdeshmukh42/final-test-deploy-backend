from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, computed_field

from app.domain.enums import ItemKind
from app.domain.installation import (
    install_pct,
    is_delivered,
    item_stage,
    mortise_progress_pct,
    polish_progress_pct,
    progress_pct,
)
from app.schemas.common import ORMModel, StrictModel

# Millimetres. Generous upper bound that still rejects typos and negative values.
Measurement = Annotated[float, Field(gt=0, le=10_000)]


class _ItemRead(ORMModel):
    id: int
    flat_id: int | None
    height: float | None
    width: float | None
    unit: str | None
    qty: int | None
    phase: str | None
    status: str | None
    pending_reasons_builder: str | None
    pending_timestamp_builder: datetime | None
    pending_reasons_carpenter: str | None
    pending_timestamp_carpenter: datetime | None
    dispatched_on: date | None
    checking_handover: bool | None
    balance_6m: bool | None
    # True while an ItemReplacement is open against this item — forces the
    # `stage` below to needs_replacement and blocks handover server-side.
    replacement_pending: bool
    # An opening site staff added themselves, not from the imported building
    # plan. Purely informational — the frontend shows it as a small tag.
    added_on_site: bool

    @computed_field  # type: ignore[prop-decorator]
    @property
    def delivered(self) -> bool:
        return is_delivered(self)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def stage(self) -> str:
        """The one lifecycle bucket this item is in: measurement,
        not_dispatched, needs_replacement, installation, handover, or
        completed."""
        return item_stage(self).value


class DoorRead(_ItemRead):
    door_type: str | None
    has_tolerance: bool | None
    height_tolerance: float | None
    width_tolerance: float | None
    opening_side: Literal["left", "right"] | None
    door_fitting: bool | None
    screw_hardware: bool | None
    lock_fitting: bool | None
    other_hardware: bool | None
    polish_filler_coat: bool | None
    polish_second_coat: bool | None
    polish_final_coat: bool | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def kind(self) -> Literal["door"]:
        return "door"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def type_code(self) -> str | None:
        return self.door_type

    @computed_field  # type: ignore[prop-decorator]
    @property
    def progress_pct(self) -> int:
        return progress_pct(self, ItemKind.DOOR)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def install_pct(self) -> int:
        return install_pct(self, ItemKind.DOOR)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def polish_progress_pct(self) -> int:
        """Only meaningful when this door's rate-card type has polish enabled;
        the frontend decides whether to show it (see RateRead.has_polish)."""
        return polish_progress_pct(self)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def mortise_progress_pct(self) -> int:
        """Only meaningful when this door's rate-card type has a mortise lock
        selected; the frontend decides whether to show it."""
        return mortise_progress_pct(self)


class FrameRead(_ItemRead):
    frame_type: str | None
    wall_width: float | None
    frame_style: Literal["standard", "wall_to_wall", "half"] | None
    jam_1st: bool | None
    jam_2nd: bool | None
    gasket_machine: bool | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def kind(self) -> Literal["frame"]:
        return "frame"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def type_code(self) -> str | None:
        return self.frame_type

    @computed_field  # type: ignore[prop-decorator]
    @property
    def progress_pct(self) -> int:
        return progress_pct(self, ItemKind.FRAME)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def install_pct(self) -> int:
        return install_pct(self, ItemKind.FRAME)


class DoorMeasurementUpdate(StrictModel):
    # Raw measured dimensions. The project's standard tolerance for this door type
    # is deducted server-side before the final height/width are stored.
    height: Measurement | None = None
    width: Measurement | None = None
    unit: Literal["mm", "cm", "inch"] = "mm"
    # Which side the door opens, as seen facing it. Optional.
    opening_side: Literal["left", "right"] | None = None


class FrameMeasurementUpdate(StrictModel):
    height: Measurement | None = None
    width: Measurement | None = None
    wall_width: Measurement | None = None
    unit: Literal["mm", "cm", "inch"] = "mm"
    frame_style: Literal["standard", "wall_to_wall", "half"] | None = None


class DoorInstallationUpdate(StrictModel):
    door_fitting: bool | None = None
    screw_hardware: bool | None = None
    lock_fitting: bool | None = None
    other_hardware: bool | None = None
    checking_handover: bool | None = None
    balance_6m: bool | None = None
    # Only relevant when this door's type has polish enabled on the rate card;
    # checking_handover is blocked server-side until all three are true.
    polish_filler_coat: bool | None = None
    polish_second_coat: bool | None = None
    polish_final_coat: bool | None = None


class FrameInstallationUpdate(StrictModel):
    jam_1st: bool | None = None
    jam_2nd: bool | None = None
    gasket_machine: bool | None = None
    checking_handover: bool | None = None
    balance_6m: bool | None = None


class PendingReasonUpdate(StrictModel):
    pending_reasons: str | None = Field(default=None, max_length=500)
