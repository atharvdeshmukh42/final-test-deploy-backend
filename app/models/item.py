from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.project import Flat


class Door(Base):
    __tablename__ = "doors"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    flat_id: Mapped[int | None] = mapped_column(ForeignKey("flats.id"))
    door_type: Mapped[str | None] = mapped_column(String, index=True)
    height: Mapped[float | None] = mapped_column(Float)
    width: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String, default="mm")
    qty: Mapped[int | None] = mapped_column(Integer, default=1)
    has_tolerance: Mapped[bool | None] = mapped_column(Boolean, default=True)
    height_tolerance: Mapped[float | None] = mapped_column(Float)
    width_tolerance: Mapped[float | None] = mapped_column(Float)
    # Which side the door opens on, as seen facing it: 'left' | 'right'. Optional.
    opening_side: Mapped[str | None] = mapped_column(String(8))
    phase: Mapped[str | None] = mapped_column(String, default="Measurement")
    status: Mapped[str | None] = mapped_column(String, default="Pending")
    pending_reasons_builder: Mapped[str | None] = mapped_column(String)
    pending_timestamp_builder: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pending_reasons_carpenter: Mapped[str | None] = mapped_column(String)
    pending_timestamp_carpenter: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set by the dispatch import: the day the item was dispatched/delivered to site.
    # Its presence is what unlocks installation — see domain.installation.is_delivered.
    dispatched_on: Mapped[date | None] = mapped_column(Date)
    # True while an ItemReplacement is open against this door (reported or
    # approved, not yet closed) — see domain.installation.item_stage, which
    # reads this to force the NEEDS_REPLACEMENT stage and block handover.
    # Kept in sync by replacement_service; never set directly elsewhere.
    replacement_pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # True for an opening site staff added themselves — found on site, not in
    # the imported building plan. Purely informational (shown as a tag);
    # nothing in the pipeline treats it differently.
    added_on_site: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    door_fitting: Mapped[bool | None] = mapped_column(Boolean, default=False)
    screw_hardware: Mapped[bool | None] = mapped_column(Boolean, default=False)
    lock_fitting: Mapped[bool | None] = mapped_column(Boolean, default=False)
    other_hardware: Mapped[bool | None] = mapped_column(Boolean, default=False)
    checking_handover: Mapped[bool | None] = mapped_column(Boolean, default=False)
    balance_6m: Mapped[bool | None] = mapped_column(Boolean, default=False)

    # Only meaningful (and only shown/enforced) when the door's rate-card type
    # has polish enabled; see domain.installation.POLISH_SUBTASKS.
    polish_filler_coat: Mapped[bool | None] = mapped_column(Boolean, default=False)
    polish_second_coat: Mapped[bool | None] = mapped_column(Boolean, default=False)
    polish_final_coat: Mapped[bool | None] = mapped_column(Boolean, default=False)

    flat: Mapped["Flat | None"] = relationship(back_populates="doors")


class Frame(Base):
    __tablename__ = "frames"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    flat_id: Mapped[int | None] = mapped_column(ForeignKey("flats.id"))
    frame_type: Mapped[str | None] = mapped_column(String, index=True)
    height: Mapped[float | None] = mapped_column(Float)
    width: Mapped[float | None] = mapped_column(Float)
    wall_width: Mapped[float | None] = mapped_column(Float)
    # Frame construction, distinct from frame_type (a room code): which of the
    # three standard classifications this frame is. When 'standard', the
    # frontend pre-fills wall_width from the project's ProjectStandardFrame
    # setting for this frame_type, but the value stored here is always
    # whatever was actually saved (still editable either way).
    frame_style: Mapped[str | None] = mapped_column(String(16))
    unit: Mapped[str | None] = mapped_column(String, default="mm")
    qty: Mapped[int | None] = mapped_column(Integer, default=1)
    phase: Mapped[str | None] = mapped_column(String, default="Measurement")
    status: Mapped[str | None] = mapped_column(String, default="Pending")
    pending_reasons_builder: Mapped[str | None] = mapped_column(String)
    pending_timestamp_builder: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pending_reasons_carpenter: Mapped[str | None] = mapped_column(String)
    pending_timestamp_carpenter: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set by the dispatch import: the day the item was dispatched/delivered to site.
    # Its presence is what unlocks installation — see domain.installation.is_delivered.
    dispatched_on: Mapped[date | None] = mapped_column(Date)
    # See Door.replacement_pending / Door.added_on_site above — same meaning here.
    replacement_pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    added_on_site: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    jam_1st: Mapped[bool | None] = mapped_column(Boolean, default=False)
    jam_2nd: Mapped[bool | None] = mapped_column(Boolean, default=False)
    gasket_machine: Mapped[bool | None] = mapped_column(Boolean, default=False)
    checking_handover: Mapped[bool | None] = mapped_column(Boolean, default=False)
    balance_6m: Mapped[bool | None] = mapped_column(Boolean, default=False)

    flat: Mapped["Flat | None"] = relationship(back_populates="frames")
