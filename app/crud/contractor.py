from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Contractor, Project
from app.services import assignment_service


def get(db: Session, contractor_id: int) -> Contractor | None:
    return db.get(Contractor, contractor_id)


def list_all(db: Session, skip: int, limit: int) -> tuple[list[Contractor], int]:
    total = db.scalar(select(func.count()).select_from(Contractor)) or 0
    stmt = select(Contractor).order_by(Contractor.name).offset(skip).limit(limit)
    return list(db.scalars(stmt).all()), total


def projects_of(db: Session, contractor_id: int) -> list[Project]:
    """Every project this contractor is on, at any scope — see
    assignment_service.project_ids_for for what counts."""
    ids = assignment_service.project_ids_for(db, contractor_id)
    if not ids:
        return []
    return list(db.scalars(select(Project).where(Project.id.in_(ids)).order_by(Project.id)).all())


def project_count(db: Session, contractor_id: int) -> int:
    return len(assignment_service.project_ids_for(db, contractor_id))


def create(db: Session, **fields: object) -> Contractor:
    contractor = Contractor(**fields)
    db.add(contractor)
    db.flush()
    return contractor
