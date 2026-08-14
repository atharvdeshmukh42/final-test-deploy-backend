"""Per-project standard frame chart: whether Standard Frame is enabled for a
frame type, and if so, its standard wall width (mm).

Frames only, keyed by frame type. Mirrors tolerance_service — the chart lists
the frame types actually present in *this* project (plus any type already
given a setting), not a global list. Consulted by the frontend to pre-fill a
frame's wall_width when that frame's frame_style is 'standard'; storage of
the frame's own wall_width is untouched by this chart.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.catalog import FRAME_TYPE_CODES
from app.domain.enums import ItemKind
from app.models import ProjectStandardFrame
from app.schemas.standard_frame import (
    StandardFrameCardRead,
    StandardFrameInput,
    StandardFrameRead,
)
from app.services import rate_service


def standard_frames_map(db: Session, project_id: int) -> dict[str, tuple[bool, float | None]]:
    """frame_type -> (is_enabled, wall_width). Missing types are absent."""
    rows = db.scalars(
        select(ProjectStandardFrame).where(ProjectStandardFrame.project_id == project_id)
    ).all()
    return {r.frame_type: (r.is_enabled, r.wall_width) for r in rows}


def _ordered(codes: set[str]) -> list[str]:
    """Catalog frame types first (in display order), then any extras alphabetically."""
    in_catalog = [c for c in FRAME_TYPE_CODES if c in codes]
    extras = sorted(c for c in codes if c not in FRAME_TYPE_CODES)
    return in_catalog + extras


def read_card(db: Session, project_id: int) -> StandardFrameCardRead:
    """Frame types this project contains (plus any already given a setting)."""
    existing = standard_frames_map(db, project_id)
    present = rate_service.types_present(db, project_id).get(ItemKind.FRAME, set())
    codes = set(present) | set(existing)
    standard_frames = [
        StandardFrameRead(
            frame_type=code,
            is_enabled=existing.get(code, (False, None))[0],
            wall_width=existing.get(code, (False, None))[1],
        )
        for code in _ordered(codes)
    ]
    return StandardFrameCardRead(project_id=project_id, standard_frames=standard_frames)


def update_card(
    db: Session, project_id: int, updates: list[StandardFrameInput]
) -> StandardFrameCardRead:
    existing = {
        r.frame_type: r
        for r in db.scalars(
            select(ProjectStandardFrame).where(ProjectStandardFrame.project_id == project_id)
        )
    }

    for update in updates:
        row = existing.get(update.frame_type)
        cleared = not update.is_enabled and update.wall_width is None
        if cleared:
            # Disabled with no value left to keep: drop the row so the type
            # reads as "no standard configured".
            if row is not None:
                db.delete(row)
        elif row is not None:
            row.is_enabled = update.is_enabled
            row.wall_width = update.wall_width
        else:
            db.add(
                ProjectStandardFrame(
                    project_id=project_id,
                    frame_type=update.frame_type,
                    is_enabled=update.is_enabled,
                    wall_width=update.wall_width,
                )
            )

    db.commit()
    return read_card(db, project_id)
