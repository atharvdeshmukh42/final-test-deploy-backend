"""Per-project standard tolerance chart: mm deducted from a door's raw measurement.

Doors only, keyed by door type. Mirrors the rate card — the chart lists the door
types actually present in *this* project (plus any type already given a tolerance),
not a global list. Height and width are deducted independently.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.catalog import DOOR_TYPE_CODES
from app.domain.enums import ItemKind
from app.models import ProjectTolerance
from app.schemas.tolerance import ToleranceCardRead, ToleranceInput, ToleranceRead
from app.services import rate_service


def tolerances_map(db: Session, project_id: int) -> dict[str, tuple[float | None, float | None]]:
    """door_type -> (height_tolerance, width_tolerance). Missing types are absent."""
    rows = db.scalars(
        select(ProjectTolerance).where(ProjectTolerance.project_id == project_id)
    ).all()
    return {r.door_type: (r.height_tolerance, r.width_tolerance) for r in rows}


def _ordered(codes: set[str]) -> list[str]:
    """Catalog door types first (in display order), then any extras alphabetically."""
    in_catalog = [c for c in DOOR_TYPE_CODES if c in codes]
    extras = sorted(c for c in codes if c not in DOOR_TYPE_CODES)
    return in_catalog + extras


def read_card(db: Session, project_id: int) -> ToleranceCardRead:
    """Door types this project contains (plus any already given a tolerance)."""
    existing = tolerances_map(db, project_id)
    present = rate_service.types_present(db, project_id).get(ItemKind.DOOR, set())
    codes = set(present) | set(existing)
    tolerances = [
        ToleranceRead(
            door_type=code,
            height_tolerance=existing.get(code, (None, None))[0],
            width_tolerance=existing.get(code, (None, None))[1],
        )
        for code in _ordered(codes)
    ]
    return ToleranceCardRead(project_id=project_id, tolerances=tolerances)


def update_card(
    db: Session, project_id: int, updates: list[ToleranceInput]
) -> ToleranceCardRead:
    existing = {
        r.door_type: r
        for r in db.scalars(
            select(ProjectTolerance).where(ProjectTolerance.project_id == project_id)
        )
    }

    for update in updates:
        row = existing.get(update.door_type)
        cleared = update.height_tolerance is None and update.width_tolerance is None
        if cleared:
            # Both dimensions cleared: drop the row so the type reads as "no tolerance".
            if row is not None:
                db.delete(row)
        elif row is not None:
            row.height_tolerance = update.height_tolerance
            row.width_tolerance = update.width_tolerance
        else:
            db.add(
                ProjectTolerance(
                    project_id=project_id,
                    door_type=update.door_type,
                    height_tolerance=update.height_tolerance,
                    width_tolerance=update.width_tolerance,
                )
            )

    db.commit()
    return read_card(db, project_id)
