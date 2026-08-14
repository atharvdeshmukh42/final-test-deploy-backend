"""A door/frame owed a replacement — damaged, wrong size, or fitted at the
wrong opening. One append-only record per incident, the same shape as
StoreDispatchReturn: nothing on the original item is mutated or deleted,
this just says "this opening needs another unit" and tracks it to a close.

Deliberately not a second Door/Frame row: cloning the item would double-count
it in every count, report and payout line. Deliberately not a serialised
"physical unit" entity either — there are no barcodes on site, so nothing
could keep that model honest. The link between two openings (a wrong-fit) is
recorded only at the one moment it matters, right here.
"""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base


class ItemReplacement(Base):
    __tablename__ = "item_replacements"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # The opening that needs a new unit. No FK — same polymorphic shape as
    # ItemEvent (item_kind + item_id, resolved against Door/Frame by the
    # service layer), because one column pair has to point at either table.
    item_kind: Mapped[str] = mapped_column(String(8), nullable=False)  # 'door' | 'frame'
    item_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # Snapshot at report time, e.g. "D2 · Flat 402" — so the queue and history
    # read correctly with no join, same as ItemEvent.item_label.
    item_label: Mapped[str | None] = mapped_column(String(120))

    # domain.enums.ReplacementReason.
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    # Only set for the two "fitted at another opening" reasons: the other
    # opening involved. Whichever side reported it, replacement_service
    # resolves and stores both — target is always "the other one" relative to
    # `item_id` above, so a single record answers the question from either
    # direction without being reported twice.
    target_item_kind: Mapped[str | None] = mapped_column(String(8))
    target_item_id: Mapped[int | None] = mapped_column(Integer)
    target_item_label: Mapped[str | None] = mapped_column(String(120))

    photo_path: Mapped[str | None] = mapped_column(String(500))
    note: Mapped[str | None] = mapped_column(String(500))

    # domain.enums.ReplacementState — reported -> rejected | approved -> sent
    # -> closed. See that enum for the full lifecycle and what counts as open.
    state: Mapped[str] = mapped_column(
        String(12), nullable=False, default="reported", server_default="reported"
    )
    # Chosen together at approval time — domain.enums.ReplacementFix / CostBearer.
    # Both stay null until the office reviews the report.
    fix: Mapped[str | None] = mapped_column(String(12))
    cost_bearer: Mapped[str | None] = mapped_column(String(12))

    # Snapshots, same pattern as ProjectExpense — the ledger reads correctly
    # even if the account is later renamed or removed.
    reported_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reported_by_label: Mapped[str | None] = mapped_column(String(120))
    reviewed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_by_label: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(String(300))

    # Set when a remade unit leaves the factory, and when the record is
    # finally closed (fitted, or a fix that needed no fitting was applied).
    resent_on: Mapped[date | None] = mapped_column(Date)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )

    project: Mapped["Project"] = relationship(back_populates="item_replacements")  # noqa: F821
