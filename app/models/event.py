from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base


class ItemEvent(Base):
    """One entry in a door/frame's history — append-only.

    A record is never edited or deleted: clearing a flag is a *new* event, not a
    mutation of the old one. Human-readable snapshots (`item_label`, `detail`,
    `actor_label`) are stored at the time of the event, so the feed still reads
    correctly even after a sub-task is renamed or a user is removed. `project_id`
    is denormalised so a project's whole feed is a single indexed query.
    """

    __tablename__ = "item_events"
    __table_args__ = (
        Index("ix_item_events_project_created", "project_id", "created_at"),
        Index("ix_item_events_item", "item_kind", "item_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    item_kind: Mapped[str] = mapped_column(String(8), nullable=False)  # 'door' | 'frame'
    item_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # A short snapshot of the item, e.g. "D2 · Flat 401", so the feed needs no join.
    item_label: Mapped[str | None] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    # Event specifics: the sub-task label, or the flag reason text.
    detail: Mapped[str | None] = mapped_column(String(300))
    # Nullable: system actions (the dispatch import predates a signed-in actor on
    # older rows). actor_label is a name snapshot, kept even if the user is deleted.
    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    actor_label: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
