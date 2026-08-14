"""Project expenses: a site-staff member submits a spend request (amount,
reason, date); an admin/supervisor verifies it by accepting or rejecting.
Mirrors payment_service's shape but adds that review step instead of
recording an already-settled cash movement.
"""

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.domain.enums import ReviewStatus, Role
from app.models import ProjectExpense, User
from app.schemas.expense import ExpenseCreate, ExpenseRead, ExpenseReview


def _read(row: ProjectExpense) -> ExpenseRead:
    return ExpenseRead.model_validate(row)


def list_for_project(db: Session, project_id: int) -> list[ExpenseRead]:
    rows = db.scalars(
        select(ProjectExpense)
        .where(ProjectExpense.project_id == project_id)
        .order_by(ProjectExpense.created_at.desc())
    ).all()
    return [_read(r) for r in rows]


def create(db: Session, project_id: int, payload: ExpenseCreate, actor: User) -> ExpenseRead:
    row = ProjectExpense(
        project_id=project_id,
        amount_paise=payload.amount_paise,
        reason=payload.reason,
        spent_on=payload.spent_on or date.today(),
        status=ReviewStatus.PENDING.value,
        requested_by_id=actor.id,
        requested_by_label=actor.full_name or actor.username,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _read(row)


def _load(db: Session, project_id: int, expense_id: int) -> ProjectExpense:
    row = db.scalars(
        select(ProjectExpense).where(
            ProjectExpense.id == expense_id, ProjectExpense.project_id == project_id
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Expense not found.")
    return row


def review(
    db: Session, project_id: int, expense_id: int, payload: ExpenseReview, actor: User
) -> ExpenseRead:
    row = _load(db, project_id, expense_id)
    if row.status != ReviewStatus.PENDING.value:
        raise ConflictError("This expense has already been reviewed.")
    row.status = payload.decision
    row.reviewed_by_id = actor.id
    row.reviewed_by_label = actor.full_name or actor.username
    row.reviewed_at = datetime.now(UTC)
    row.review_note = payload.note
    db.commit()
    db.refresh(row)
    return _read(row)


def delete(db: Session, project_id: int, expense_id: int, actor: User) -> None:
    """Admin/supervisor may remove any request; the requester may cancel
    their own while it's still pending — once reviewed, it's the record."""
    row = _load(db, project_id, expense_id)
    is_manager = actor.role in (Role.ADMIN, Role.SUPERVISOR, Role.ACCOUNTS)
    is_own_pending = (
        row.requested_by_id == actor.id and row.status == ReviewStatus.PENDING.value
    )
    if not is_manager and not is_own_pending:
        raise PermissionDeniedError()
    db.delete(row)
    db.commit()
