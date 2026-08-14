from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str | None] = mapped_column(String, index=True)
    customer_name: Mapped[str | None] = mapped_column(String, index=True)
    # The project-wide *default* contractor: who installs any floor/flat that
    # hasn't been assigned to someone else. Floors and flats each carry their
    # own optional override, so one project can be split between several
    # contractors — see domain.assignment.holder_of, which resolves
    # flat > floor > project. Unassigned is allowed at every level.
    contractor_id: Mapped[int | None] = mapped_column(
        ForeignKey("contractors.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # 'active' | 'completed' (see domain.enums.ProjectStatus). Active by default;
    # drives the default filter on the project list and the Store/Accounts
    # landing pages.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")

    # Site contact info, editable from the same dialog as name/customer.
    location: Mapped[str | None] = mapped_column(String(255), index=True)
    address: Mapped[str | None] = mapped_column(String(1000))
    phone: Mapped[str | None] = mapped_column(String(32))
    map_link: Mapped[str | None] = mapped_column(String(500))

    # Pre-fill amounts used when a door type's polish/mortise-lock checkbox is
    # turned on in the rate card; do not themselves affect payout.
    default_polish_price_paise: Mapped[int | None] = mapped_column(Integer)
    default_mortise_price_paise: Mapped[int | None] = mapped_column(Integer)

    floors: Mapped[list["Floor"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="Floor.id"
    )
    contractor: Mapped["Contractor | None"] = relationship(  # noqa: F821
        back_populates="projects"
    )
    rates: Mapped[list["ProjectRate"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    tolerances: Mapped[list["ProjectTolerance"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    standard_frames: Mapped[list["ProjectStandardFrame"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    payments: Mapped[list["ContractorPayment"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    mortise_lock_types: Mapped[list["MortiseLockType"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    staff: Mapped[list["User"]] = relationship(  # noqa: F821
        secondary="project_staff", back_populates="assigned_projects"
    )
    store_items: Mapped[list["StoreItem"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    store_dispatches: Mapped[list["StoreDispatch"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    store_utilization_lines: Mapped[list["StoreUtilizationLine"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    store_requests: Mapped[list["StoreRequest"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    expenses: Mapped[list["ProjectExpense"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    contacts: Mapped[list["ProjectContact"]] = relationship(  # noqa: F821
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectContact.sort_order, ProjectContact.id",
    )
    door_specs: Mapped[list["ProjectDoorSpec"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    frame_specs: Mapped[list["ProjectFrameSpec"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    item_replacements: Mapped[list["ItemReplacement"]] = relationship(  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )


class Floor(Base):
    __tablename__ = "floors"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    floor_number: Mapped[str | None] = mapped_column(String, index=True)
    # Overrides the project's default contractor for this whole floor. NULL
    # means "not overridden here" — fall through to the project.
    contractor_id: Mapped[int | None] = mapped_column(
        ForeignKey("contractors.id", ondelete="SET NULL"), index=True
    )

    project: Mapped["Project | None"] = relationship(back_populates="floors")
    contractor: Mapped["Contractor | None"] = relationship()  # noqa: F821
    flats: Mapped[list["Flat"]] = relationship(
        back_populates="floor", cascade="all, delete-orphan", order_by="Flat.id"
    )


class Flat(Base):
    __tablename__ = "flats"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    floor_id: Mapped[int | None] = mapped_column(ForeignKey("floors.id"))
    flat_number: Mapped[str | None] = mapped_column(String, index=True)
    # The narrowest override — beats both the floor's and the project's. NULL
    # means "not overridden here"; see domain.assignment.holder_of.
    contractor_id: Mapped[int | None] = mapped_column(
        ForeignKey("contractors.id", ondelete="SET NULL"), index=True
    )

    floor: Mapped["Floor | None"] = relationship(back_populates="flats")
    contractor: Mapped["Contractor | None"] = relationship()  # noqa: F821
    doors: Mapped[list["Door"]] = relationship(  # noqa: F821
        back_populates="flat", cascade="all, delete-orphan", order_by="Door.id"
    )
    frames: Mapped[list["Frame"]] = relationship(  # noqa: F821
        back_populates="flat", cascade="all, delete-orphan", order_by="Frame.id"
    )
