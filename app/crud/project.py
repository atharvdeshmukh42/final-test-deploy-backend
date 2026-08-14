from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Flat, Floor, Project, project_staff


def get(db: Session, project_id: int) -> Project | None:
    return db.get(Project, project_id)


def get_with_staff(db: Session, project_id: int) -> Project | None:
    stmt = (
        select(Project)
        .where(Project.id == project_id)
        .options(selectinload(Project.staff))
    )
    return db.scalars(stmt).unique().one_or_none()


def list_page(
    db: Session, skip: int, limit: int, *, staff_user_id: int | None = None
) -> tuple[list[Project], int]:
    """All projects, or — when staff_user_id is given — only the ones that user
    is assigned to. Site staff never see projects outside their assignments."""
    count_stmt = select(func.count()).select_from(Project)
    stmt = select(Project).options(
        selectinload(Project.contractor), selectinload(Project.contacts)
    )

    if staff_user_id is not None:
        join_on = project_staff.c.project_id == Project.id
        where = project_staff.c.user_id == staff_user_id
        count_stmt = count_stmt.join(project_staff, join_on).where(where)
        stmt = stmt.join(project_staff, join_on).where(where)

    total = db.scalar(count_stmt) or 0
    stmt = stmt.order_by(Project.id).offset(skip).limit(limit)
    return list(db.scalars(stmt).all()), total


def get_with_structure(db: Session, project_id: int) -> Project | None:
    """Load the whole tree in a handful of queries instead of one per node."""
    stmt = (
        select(Project)
        .where(Project.id == project_id)
        .options(
            selectinload(Project.contractor),
            selectinload(Project.contacts),
            selectinload(Project.staff),
            selectinload(Project.floors)
            .selectinload(Floor.flats)
            .selectinload(Flat.doors),
            selectinload(Project.floors)
            .selectinload(Floor.flats)
            .selectinload(Flat.frames),
        )
    )
    return db.scalars(stmt).unique().one_or_none()


def create(db: Session, *, name: str, customer_name: str | None) -> Project:
    project = Project(name=name, customer_name=customer_name)
    db.add(project)
    db.flush()
    return project
