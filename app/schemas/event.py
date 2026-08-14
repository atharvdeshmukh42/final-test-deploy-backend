from datetime import datetime

from app.schemas.common import ORMModel


class ItemEventRead(ORMModel):
    """One entry in the item history / project activity feed."""

    id: int
    project_id: int
    item_kind: str
    item_id: int
    item_label: str | None
    event_type: str
    detail: str | None
    actor_label: str | None
    created_at: datetime
