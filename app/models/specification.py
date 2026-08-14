from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base


class ProjectContact(Base):
    """A site contact for a project: name + phone. A project can have several
    (site supervisor, watchman, owner's representative, ...); shown as a list
    on the project view's location card."""

    __tablename__ = "project_contacts"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    project: Mapped["Project"] = relationship(back_populates="contacts")  # noqa: F821


class ProjectDoorSpec(Base):
    """One door order spec for a project, digitizing the DOOR FORMAT paper
    form (wood, grade, lipping, design, laminate, qty, rate, door type). Freely
    add-able — `label` is a user-chosen name (e.g. "Main Door", "Study Door"),
    not a fixed category; a project can have any number of these."""

    __tablename__ = "project_door_specs"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(60), nullable=False)

    thickness: Mapped[str | None] = mapped_column(String(64))
    wood: Mapped[str | None] = mapped_column(String(64))
    grade: Mapped[str | None] = mapped_column(String(32))
    lipping: Mapped[str | None] = mapped_column(String(8))  # 'Yes' | 'No'
    door_design: Mapped[str | None] = mapped_column(String(32))
    design_front: Mapped[str | None] = mapped_column(String(120))
    design_back: Mapped[str | None] = mapped_column(String(120))
    total_qty: Mapped[int | None] = mapped_column(Integer)
    laminate_no_company: Mapped[str | None] = mapped_column(String(200))
    rate_paise: Mapped[int | None] = mapped_column(Integer)
    door_type: Mapped[str | None] = mapped_column(String(32))

    project: Mapped["Project"] = relationship(back_populates="door_specs")  # noqa: F821


class ProjectFrameSpec(Base):
    """One frame order spec for a project, digitizing the Frame Order
    Checklist. Freely add-able like ProjectDoorSpec — `label` is a user-chosen
    name, a project can have any number of these."""

    __tablename__ = "project_frame_specs"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(60), nullable=False)

    frame_type: Mapped[str | None] = mapped_column(String(64))
    frame_style: Mapped[str | None] = mapped_column(String(16))  # 'Wall to Wall' | 'Standard'
    wall_thickness: Mapped[str | None] = mapped_column(String(64))
    frame_thickness: Mapped[str | None] = mapped_column(String(64))
    laminate_selection: Mapped[str | None] = mapped_column(String(200))
    dati_check: Mapped[str | None] = mapped_column(String(64))
    cover_molding: Mapped[str | None] = mapped_column(String(120))
    rubber_seal_gasket: Mapped[str | None] = mapped_column(String(32))

    jamb_1_mm: Mapped[float | None] = mapped_column(Float)
    jamb_2_mm: Mapped[float | None] = mapped_column(Float)
    freight_by: Mapped[str | None] = mapped_column(String(16))
    additional_specifications: Mapped[str | None] = mapped_column(String(2000))

    project: Mapped["Project"] = relationship(back_populates="frame_specs")  # noqa: F821
