"""Store: material/consumable catalog, dispatch, and utilization — all
scoped per project, mirroring rates and tolerances. A project-wide catalog
keeps the item picker short and relevant instead of accumulating every
material ever used across every job.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.domain.enums import ReviewStatus


class StoreItem(Base):
    """One material or consumable in one project's catalog.

    Materials are tracked per unit (one door needs one lock, so utilization
    rows can reference them). Consumables are sent and used in bulk and are
    never tied to a per-door quantity. Scoped per project — like mortise lock
    types — so the picker only ever shows what's relevant to the current job.
    """

    __tablename__ = "store_items"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    specification: Mapped[str | None] = mapped_column(String(300))
    brand: Mapped[str | None] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12), nullable=False)  # 'material' | 'consumable'
    image_path: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    project: Mapped["Project"] = relationship(back_populates="store_items")  # noqa: F821
    dispatch_lines: Mapped[list["StoreDispatchLine"]] = relationship(back_populates="item")
    utilization_lines: Mapped[list["StoreUtilizationLine"]] = relationship(back_populates="item")


class StoreDispatch(Base):
    """One batch of material/consumables sent to a project on a given day."""

    __tablename__ = "store_dispatches"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    note: Mapped[str | None] = mapped_column(String(500))
    # Snapshot of the sender's name so history reads correctly even if the
    # account is later renamed or deactivated; dispatched_by_id is the actual
    # reference, for a real audit trail (nullable — legacy rows and any
    # future system-initiated dispatch may have no user behind them).
    dispatched_by: Mapped[str | None] = mapped_column(String(200))
    dispatched_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )

    project: Mapped["Project"] = relationship(back_populates="store_dispatches")  # noqa: F821
    lines: Mapped[list["StoreDispatchLine"]] = relationship(
        back_populates="dispatch", cascade="all, delete-orphan", order_by="StoreDispatchLine.id"
    )


class StoreDispatchLine(Base):
    """One item + quantity within a dispatch batch."""

    __tablename__ = "store_dispatch_lines"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    dispatch_id: Mapped[int] = mapped_column(
        ForeignKey("store_dispatches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_item_id: Mapped[int] = mapped_column(
        ForeignKey("store_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # Snapshotted at dispatch time so history and stock totals stay correct
    # even if the catalog item is later renamed or reclassified.
    item_name: Mapped[str] = mapped_column(String(200), nullable=False)
    item_kind: Mapped[str] = mapped_column(String(12), nullable=False)

    dispatch: Mapped["StoreDispatch"] = relationship(back_populates="lines")
    item: Mapped["StoreItem"] = relationship(back_populates="dispatch_lines")
    returns: Mapped[list["StoreDispatchReturn"]] = relationship(
        back_populates="line", cascade="all, delete-orphan", order_by="StoreDispatchReturn.id"
    )


class StoreDispatchReturn(Base):
    """Material brought back from a dispatch line — wrong item sent, wrong
    quantity, etc. Never mutates or deletes the original line (that stays the
    honest record of what was sent); this is a separate, additive entry, the
    same append-only shape as the dispatch itself. Quantity-aware so a partial
    return (e.g. 3 of 5 sent back) is representable."""

    __tablename__ = "store_dispatch_returns"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    dispatch_line_id: Mapped[int] = mapped_column(
        ForeignKey("store_dispatch_lines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    returned_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    returned_by_label: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )

    line: Mapped["StoreDispatchLine"] = relationship(back_populates="returns")


class StoreUtilizationLine(Base):
    """How much of one material a single door/frame of a given type consumes.

    Per project, like ProjectRate: what a Flush door needs on one job can
    differ from another. Consumables never appear here — see StoreItem.kind.
    """

    __tablename__ = "store_utilization_lines"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "item_kind", "type_code", "store_item_id",
            name="uq_store_utilization_line",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_kind: Mapped[str] = mapped_column(String(8), nullable=False)  # 'door' | 'frame'
    type_code: Mapped[str] = mapped_column(String(32), nullable=False)
    store_item_id: Mapped[int] = mapped_column(
        ForeignKey("store_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    qty_per_unit: Mapped[int] = mapped_column(Integer, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="store_utilization_lines")  # noqa: F821
    item: Mapped["StoreItem"] = relationship(back_populates="utilization_lines")


class StoreRequest(Base):
    """A site-staff member's material request — a cart of items/quantities,
    submitted for a project. Store (or admin/supervisor) reviews it: accepting
    dispatches exactly the requested lines (creating the same StoreDispatch a
    direct dispatch would) and links back via dispatch_id; rejecting leaves no
    dispatch. Same request/review shape as ProjectExpense and
    ContractorPayment — status + requested_by/reviewed_by snapshots."""

    __tablename__ = "store_requests"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    note: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default=ReviewStatus.PENDING, server_default=ReviewStatus.PENDING
    )
    requested_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    requested_by_label: Mapped[str | None] = mapped_column(String(120))
    reviewed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_by_label: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(String(500))
    # Set when accepted — the dispatch this request became.
    dispatch_id: Mapped[int | None] = mapped_column(
        ForeignKey("store_dispatches.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )

    project: Mapped["Project"] = relationship(back_populates="store_requests")  # noqa: F821
    dispatch: Mapped["StoreDispatch | None"] = relationship()
    lines: Mapped[list["StoreRequestLine"]] = relationship(
        back_populates="request", cascade="all, delete-orphan", order_by="StoreRequestLine.id"
    )


class StoreRequestLine(Base):
    """One item + requested quantity within a material request."""

    __tablename__ = "store_request_lines"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("store_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_item_id: Mapped[int] = mapped_column(
        ForeignKey("store_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # Snapshotted at request time, same reasoning as StoreDispatchLine.
    item_name: Mapped[str] = mapped_column(String(200), nullable=False)
    item_kind: Mapped[str] = mapped_column(String(12), nullable=False)

    request: Mapped["StoreRequest"] = relationship(back_populates="lines")
    item: Mapped["StoreItem"] = relationship()
