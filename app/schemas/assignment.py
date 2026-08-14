from datetime import datetime

from pydantic import Field

from app.domain.enums import AssignmentScope, ItemKind
from app.schemas.common import StrictModel


class AssignmentInput(StrictModel):
    """Put one contractor on one part of a project, or clear it.

    `contractor_id=None` clears the assignment at that level, dropping it back
    to whatever covers it more broadly (a flat falls to its floor, a floor to
    the project default, the project default to nobody).
    """

    scope: AssignmentScope
    # Required for their own scope, ignored otherwise.
    floor_id: int | None = None
    flat_id: int | None = None
    contractor_id: int | None = None


class AssignmentUpdate(StrictModel):
    assignments: list[AssignmentInput] = Field(min_length=1, max_length=500)
    # Freeze what the outgoing contractor has earned on the affected items
    # before the work moves. Off only for correcting an assignment that was
    # made in error, where no work has actually changed hands.
    capture_handover: bool = True
    note: str | None = Field(default=None, max_length=500)


class FlatAssignmentRead(StrictModel):
    flat_id: int
    flat_number: str | None
    # The override set directly on this flat, if any.
    contractor_id: int | None
    contractor_name: str | None
    # Who actually covers it once flat > floor > project is resolved.
    effective_contractor_id: int | None
    effective_contractor_name: str | None
    item_count: int


class FloorAssignmentRead(StrictModel):
    floor_id: int
    floor_number: str | None
    contractor_id: int | None
    contractor_name: str | None
    effective_contractor_id: int | None
    flats: list[FlatAssignmentRead]


class ProjectAssignmentsRead(StrictModel):
    """The project's contractor split, top to bottom."""

    project_id: int
    # The project-wide default: covers every floor/flat not overridden.
    default_contractor_id: int | None
    default_contractor_name: str | None
    floors: list[FloorAssignmentRead]


class AssignmentRead(StrictModel):
    """One contractor's share of one project, in words."""

    contractor_id: int
    scope_label: str | None
    parts: list[str]


class HandoverPreview(StrictModel):
    """What applying a set of assignments would freeze, before committing."""

    frozen_paise: int


class HandoverCreditRead(StrictModel):
    item_kind: ItemKind
    item_id: int
    item_label: str | None
    earned_paise: int
    progress_pct: int


class HandoverRead(StrictModel):
    """One recorded handover: what moved, between whom, and what was frozen."""

    id: int
    scope: AssignmentScope
    scope_label: str | None
    from_contractor_id: int
    from_contractor_name: str | None
    # Null when the scope was unassigned rather than passed on.
    to_contractor_id: int | None
    to_contractor_name: str | None
    frozen_paise: int
    item_count: int
    note: str | None
    created_by_label: str | None
    happened_at: datetime
    credits: list[HandoverCreditRead]
