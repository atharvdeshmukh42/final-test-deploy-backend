from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base


class Contractor(Base):
    """A firm/person hired to install doors and frames.

    The GST/Aadhaar/PAN fields are KYC identifiers: sensitive PII. They are only
    ever returned by supervisor+admin endpoints, masked in list views, and never
    logged. Encryption at rest would be the next hardening step.
    """

    __tablename__ = "contractors"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    company: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(255))
    location: Mapped[str | None] = mapped_column(String(255))
    gst_number: Mapped[str | None] = mapped_column(String(32))
    aadhaar_number: Mapped[str | None] = mapped_column(String(20))
    pan_number: Mapped[str | None] = mapped_column(String(16))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now()
    )

    projects: Mapped[list["Project"]] = relationship(  # noqa: F821
        back_populates="contractor", order_by="Project.id"
    )
    payments: Mapped[list["ContractorPayment"]] = relationship(
        back_populates="contractor", cascade="all, delete-orphan"
    )


class ProjectRate(Base):
    """Price for one door/frame type on one project, in integer paise.

    Rates are per project (a rate negotiated for one job does not apply to
    another). A row exists only for types that have been priced; an item whose
    type has no row earns nothing until one is set.

    `contractor_id` splits the card two ways, the same default/override shape
    as RoleAccessDefault vs ProjectStaffAccess:

    - NULL  — the project's **default** card, used by any contractor who has no
      row of their own for that type.
    - set   — that one contractor's **override**, for a type they negotiated
      differently. Partial is fine; unlisted types still fall back to default.

    See rate_service.rates_map, which resolves override-then-default.
    """

    __tablename__ = "project_rates"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "contractor_id", "item_kind", "type_code", name="uq_project_rate"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # NULL = the project default card. NULLs compare as distinct in a unique
    # constraint on both SQLite and Postgres, so the constraint above cannot
    # enforce one default row per type; rate_service.update_card upserts
    # through a dict keyed by (contractor_id, kind, code), which does.
    contractor_id: Mapped[int | None] = mapped_column(
        ForeignKey("contractors.id", ondelete="CASCADE"), index=True
    )
    item_kind: Mapped[str] = mapped_column(String(8), nullable=False)  # 'door' | 'frame'
    type_code: Mapped[str] = mapped_column(String(8), nullable=False)
    # Nullable so a row can price the add-ons without pricing the base: on an
    # override card that means "keep the default's base rate, I only negotiated
    # polish"; on the default card it means the type is add-on-only. Either way
    # a NULL base earns nothing on its own (domain.payout treats a missing rate
    # as unrated).
    price_paise: Mapped[int | None] = mapped_column(Integer)

    # Door-only add-ons (never meaningful when item_kind == 'frame'; the service
    # layer forces these back to False/None whenever a frame row is written).
    #
    # `has_polish` and `mortise_lock_type_id` say what work the door *needs* —
    # a project-wide fact, so they live on the default card only and are
    # ignored on an override row. The two prices are what a contractor charges
    # for that work, and those are what an override actually varies.
    has_polish: Mapped[bool | None] = mapped_column(Boolean, default=False)
    polish_price_paise: Mapped[int | None] = mapped_column(Integer)
    mortise_lock_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("mortise_lock_types.id", ondelete="SET NULL"), index=True
    )
    mortise_price_paise: Mapped[int | None] = mapped_column(Integer)

    project: Mapped["Project"] = relationship(back_populates="rates")  # noqa: F821
    mortise_lock_type: Mapped["MortiseLockType | None"] = relationship(  # noqa: F821
        back_populates="rates"
    )


class ProjectTolerance(Base):
    """Standard measurement tolerance (mm) for one door type on one project.

    Doors only. When a door of this type is measured, its tolerance is deducted
    from the raw height/width before the final dimensions are stored. Height and
    width are deducted independently. A row exists only for types a tolerance has
    been set on; a type with no row deducts nothing.
    """

    __tablename__ = "project_tolerances"
    __table_args__ = (
        UniqueConstraint("project_id", "door_type", name="uq_project_tolerance"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    door_type: Mapped[str] = mapped_column(String(32), nullable=False)
    height_tolerance: Mapped[float | None] = mapped_column(Float)
    width_tolerance: Mapped[float | None] = mapped_column(Float)

    project: Mapped["Project"] = relationship(back_populates="tolerances")  # noqa: F821


class ProjectStandardFrame(Base):
    """Standard wall width (mm) for one frame type on one project, when that
    type has Standard Frame enabled.

    Frames only, keyed by frame_type (a room code, e.g. "MB" — see
    domain.catalog.FRAME_TYPE_CODES). Distinct from a frame's own
    frame_style: this row is the project-wide *setting* consulted to
    pre-fill a frame's wall_width when its frame_style is 'standard'. A row
    exists only for a type that's been enabled or given a value; a type with
    no row has no standard configured.
    """

    __tablename__ = "project_standard_frames"
    __table_args__ = (
        UniqueConstraint("project_id", "frame_type", name="uq_project_standard_frame"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    frame_type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    wall_width: Mapped[float | None] = mapped_column(Float)

    project: Mapped["Project"] = relationship(back_populates="standard_frames")  # noqa: F821


class ContractorPayment(Base):
    """One payment made to a contractor for a project's work, in integer paise.

    Money paid TO the contractor — distinct from ProjectExpense (out-of-pocket
    site spend). Payments are per project and can be partial: the outstanding
    balance for a project is its earned payout minus the sum of its payments.
    Recorded directly by admin/supervisor/accounts (no request/approve step —
    that's the Expense flow); the rows form the payment history.
    """

    __tablename__ = "contractor_payments"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    contractor_id: Mapped[int] = mapped_column(
        ForeignKey("contractors.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    contractor: Mapped["Contractor"] = relationship(back_populates="payments")
    project: Mapped["Project"] = relationship(back_populates="payments")  # noqa: F821


class ContractorHandover(Base):
    """One moment a scope of work changed hands, and what the outgoing
    contractor had earned on it up to then.

    Payout is computed live from the current checklist (domain.payout), so
    without this a reassignment would silently move every rupee the outgoing
    contractor earned onto the incoming one. This record freezes their share:
    the header says what moved and when, and `credits` holds the frozen amount
    per item. See assignment_service.reconcile.

    Append-only history — nothing here is edited once written.
    """

    __tablename__ = "contractor_handovers"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Who handed over. Always set — a handover with no outgoing contractor has
    # nothing to freeze and is never recorded.
    from_contractor_id: Mapped[int] = mapped_column(
        ForeignKey("contractors.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Who picked it up. NULL when the scope was simply unassigned: the work
    # still stops being theirs, and their earnings still need freezing.
    to_contractor_id: Mapped[int | None] = mapped_column(
        ForeignKey("contractors.id", ondelete="SET NULL"), index=True
    )

    # domain.enums.AssignmentScope — which level was reassigned. floor_id and
    # flat_id are set only for their own scope; both NULL for 'project'. No
    # ondelete=CASCADE to floors/flats: the money record must outlive a
    # restructure of the building plan, so these are SET NULL and the labels
    # below are what the statement actually prints.
    scope: Mapped[str] = mapped_column(String(8), nullable=False)
    floor_id: Mapped[int | None] = mapped_column(ForeignKey("floors.id", ondelete="SET NULL"))
    flat_id: Mapped[int | None] = mapped_column(ForeignKey("flats.id", ondelete="SET NULL"))
    # Snapshot at handover time, e.g. "Floor 4" or "Flat 402" — same pattern as
    # ItemEvent.item_label, so history reads correctly with no join.
    scope_label: Mapped[str | None] = mapped_column(String(120))

    note: Mapped[str | None] = mapped_column(String(500))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by_label: Mapped[str | None] = mapped_column(String(120))
    happened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )

    credits: Mapped[list["ItemEarningCredit"]] = relationship(
        back_populates="handover", cascade="all, delete-orphan"
    )


class ItemEarningCredit(Base):
    """Money one contractor has locked in on one door/frame, frozen at the
    moment that item's work passed to somebody else.

    Per item rather than a per-handover lump sum: a floor handed to B can later
    be re-split flat-by-flat to C, and only per-item credits let the successor's
    live earning be reduced by exactly what was already paid out on that item.

    The arithmetic (see domain.assignment.contractor_earnings):

        current holder earns  max(0, live_earning − Σ credits on the item)
        past holder earns     Σ their own credits

    so the project total is never double-counted however many times an item
    changes hands.
    """

    __tablename__ = "item_earning_credits"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    handover_id: Mapped[int] = mapped_column(
        ForeignKey("contractor_handovers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # The OUTGOING contractor — whose earnings these are.
    contractor_id: Mapped[int] = mapped_column(
        ForeignKey("contractors.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Polymorphic item reference, same shape as ItemEvent/ItemReplacement: one
    # column pair has to point at either doors or frames.
    item_kind: Mapped[str] = mapped_column(String(8), nullable=False)  # 'door' | 'frame'
    item_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    item_label: Mapped[str | None] = mapped_column(String(120))

    # The *increment* frozen at this handover (their live earning minus
    # whatever was already credited on this item), never a running total —
    # that is what makes repeated handovers sum correctly. Includes the
    # mortise/polish add-on streams.
    earned_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    # What the checklist stood at, kept for the statement so the frozen figure
    # can be explained rather than just asserted.
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    handover: Mapped["ContractorHandover"] = relationship(back_populates="credits")
