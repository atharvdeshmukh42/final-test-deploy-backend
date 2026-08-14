"""Contractor payments: a per-project ledger of what has actually been paid.

Money paid TO the contractor, recorded directly by admin/supervisor/accounts —
there is no request/approve step (that's the Expense flow). The earned amount
is computed live by payout_service; the outstanding balance is earned minus
the sum of payments.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, NotFoundError
from app.models import ContractorPayment, Project
from app.services import assignment_service


def _project_for(db: Session, contractor_id: int, project_id: int) -> Project:
    """A project may be split between contractors, so "is this theirs?" means
    holding a scope anywhere on it — or having earnings frozen there from a
    handover, which is exactly the case where a final settlement still needs
    paying."""
    project = db.get(Project, project_id)
    if project is None or not assignment_service.is_on_project(db, project_id, contractor_id):
        raise DomainError("That project is not assigned to this contractor.")
    return project


def record(
    db: Session,
    *,
    contractor_id: int,
    project_id: int,
    amount_paise: int,
    paid_on: date | None,
    note: str | None,
) -> ContractorPayment:
    _project_for(db, contractor_id, project_id)
    payment = ContractorPayment(
        contractor_id=contractor_id,
        project_id=project_id,
        amount_paise=amount_paise,
        paid_on=paid_on or date.today(),
        note=(note or None),
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


def history_for(db: Session, contractor_id: int) -> list[ContractorPayment]:
    return list(
        db.scalars(
            select(ContractorPayment)
            .where(ContractorPayment.contractor_id == contractor_id)
            .order_by(ContractorPayment.paid_on.desc(), ContractorPayment.id.desc())
        )
    )


def for_project(db: Session, project_id: int) -> list[ContractorPayment]:
    return list(
        db.scalars(
            select(ContractorPayment)
            .where(ContractorPayment.project_id == project_id)
            .order_by(ContractorPayment.paid_on.desc(), ContractorPayment.id.desc())
        )
    )


def paid_by_project(db: Session, contractor_id: int) -> dict[int, int]:
    """project_id -> total paise paid so far."""
    totals: dict[int, int] = {}
    for row in db.scalars(
        select(ContractorPayment).where(ContractorPayment.contractor_id == contractor_id)
    ):
        totals[row.project_id] = totals.get(row.project_id, 0) + row.amount_paise
    return totals


def delete(db: Session, contractor_id: int, payment_id: int) -> None:
    payment = db.get(ContractorPayment, payment_id)
    if payment is None or payment.contractor_id != contractor_id:
        raise NotFoundError("Payment not found.")
    db.delete(payment)
    db.commit()
