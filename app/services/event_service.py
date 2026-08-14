"""Records and reads the item activity log (append-only history).

`record` only stages the row on the session — the calling service owns the
commit, so an event and the change it describes land in one transaction. The
read helpers back the per-item timeline and the project-wide activity feed.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import EventType, ItemKind
from app.models import ItemEvent, User


def actor_label(actor: User | None) -> str | None:
    if actor is None:
        return None
    return actor.full_name or actor.username


def record(
    db: Session,
    *,
    project_id: int,
    item_kind: ItemKind,
    item_id: int,
    event_type: EventType,
    item_label: str | None = None,
    detail: str | None = None,
    actor: User | None = None,
) -> None:
    """Stage one history row. Does not commit — the caller's transaction does."""
    db.add(
        ItemEvent(
            project_id=project_id,
            item_kind=item_kind.value,
            item_id=item_id,
            item_label=item_label,
            event_type=event_type.value,
            detail=detail,
            actor_id=actor.id if actor else None,
            actor_label=actor_label(actor),
        )
    )


def project_feed(db: Session, project_id: int, *, limit: int = 60) -> list[ItemEvent]:
    """Most recent events across a whole project, newest first."""
    stmt = (
        select(ItemEvent)
        .where(ItemEvent.project_id == project_id)
        .order_by(ItemEvent.created_at.desc(), ItemEvent.id.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


def item_timeline(db: Session, kind: ItemKind, item_id: int) -> list[ItemEvent]:
    """The full history of one item, newest first."""
    stmt = (
        select(ItemEvent)
        .where(ItemEvent.item_kind == kind.value, ItemEvent.item_id == item_id)
        .order_by(ItemEvent.created_at.desc(), ItemEvent.id.desc())
    )
    return list(db.scalars(stmt).all())
