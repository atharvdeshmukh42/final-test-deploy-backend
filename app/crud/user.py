from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.domain.enums import Role
from app.models import User


def get(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)


def get_by_username_or_email(db: Session, username: str, email: str) -> User | None:
    return db.scalars(
        select(User).where((User.username == username) | (User.email == email))
    ).first()


def _enriched(stmt):
    return stmt.options(
        selectinload(User.manager),
        selectinload(User.staff),
        selectinload(User.assigned_projects),
    )


def list_all(db: Session, *, skip: int, limit: int) -> tuple[list[User], int]:
    """Every user — admin's view of the whole organization."""
    total = db.scalar(select(func.count()).select_from(User)) or 0
    stmt = _enriched(select(User)).order_by(User.id).offset(skip).limit(limit)
    return list(db.scalars(stmt).unique().all()), total


def list_site_staff(db: Session, *, skip: int, limit: int) -> tuple[list[User], int]:
    """Every site-staff user — a supervisor's view of the whole workforce."""
    where = User.role == Role.SITE_STAFF
    total = db.scalar(select(func.count()).select_from(User).where(where)) or 0
    stmt = _enriched(select(User).where(where)).order_by(User.id).offset(skip).limit(limit)
    return list(db.scalars(stmt).unique().all()), total


def all_site_staff(db: Session) -> list[User]:
    """Every site-staff user — any admin or supervisor can assign them to a project."""
    stmt = select(User).where(User.role == Role.SITE_STAFF).order_by(User.id)
    return list(db.scalars(stmt).all())
