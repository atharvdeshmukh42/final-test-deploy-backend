"""Per-project mortise lock type catalog.

Doors only: a rate-card row for a door type can point at one of these to say
"doors of this type use this lock". Scoped per project, mirroring rates and
tolerances.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models import MortiseLockType, ProjectRate
from app.schemas.mortise_lock import (
    MortiseLockTypeCreate,
    MortiseLockTypeRead,
    MortiseLockTypeUpdate,
)


def list_for_project(db: Session, project_id: int) -> list[MortiseLockTypeRead]:
    rows = db.scalars(
        select(MortiseLockType)
        .where(MortiseLockType.project_id == project_id)
        .order_by(MortiseLockType.name)
    ).all()
    return [MortiseLockTypeRead.model_validate(r) for r in rows]


def _load(db: Session, project_id: int, lock_id: int) -> MortiseLockType:
    row = db.scalars(
        select(MortiseLockType).where(
            MortiseLockType.id == lock_id, MortiseLockType.project_id == project_id
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Mortise lock type not found.")
    return row


def create(
    db: Session, project_id: int, payload: MortiseLockTypeCreate
) -> MortiseLockTypeRead:
    row = MortiseLockType(project_id=project_id, **payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return MortiseLockTypeRead.model_validate(row)


def update(
    db: Session, project_id: int, lock_id: int, payload: MortiseLockTypeUpdate
) -> MortiseLockTypeRead:
    row = _load(db, project_id, lock_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return MortiseLockTypeRead.model_validate(row)


def delete(db: Session, project_id: int, lock_id: int) -> None:
    row = _load(db, project_id, lock_id)
    in_use = db.scalar(
        select(func.count())
        .select_from(ProjectRate)
        .where(ProjectRate.mortise_lock_type_id == lock_id)
    )
    if in_use:
        raise ConflictError(
            f"Can't delete \"{row.name}\": {in_use} door type"
            f"{'s' if in_use != 1 else ''} on the rate card still use it. "
            "Unselect it from those door types first."
        )
    db.delete(row)
    db.commit()
