"""The per-project Transaction view: a single, summarized, chronological feed
merging material dispatches, still-open material requests, material returns,
payments, and expenses. Computed live from the existing tables — no new
table, same philosophy as payout_service ("always live from current data,
never stored"), so nothing can drift out of sync with the records it
summarizes.

A material request that's been accepted already has its own dispatch entry
(the request just links to it), so only still-open requests (pending or
rejected — nothing resulted in a dispatch) get their own line here.
"""

from sqlalchemy.orm import Session

from app.domain.enums import ReviewStatus
from app.schemas.transaction import ProjectTransactionFeed, TransactionEntry
from app.services import expense_service, payment_service, store_service


def _dispatch_entries(db: Session, project_id: int) -> list[TransactionEntry]:
    entries = []
    for d in store_service.list_dispatches(db, project_id):
        names = ", ".join(f"{line.quantity}× {line.item_name}" for line in d.lines[:3])
        if len(d.lines) > 3:
            names += f" +{len(d.lines) - 3} more"
        entries.append(TransactionEntry(
            kind="dispatch",
            title="Material dispatched",
            detail=names or None,
            amount_paise=None,
            status=None,
            actor_label=d.dispatched_by,
            occurred_at=d.created_at,
        ))
    return entries


def _return_entries(db: Session, project_id: int) -> list[TransactionEntry]:
    entries = []
    for r in store_service.list_returns(db, project_id):
        entries.append(TransactionEntry(
            kind="return",
            title="Material returned",
            detail=f"{r.quantity}× {r.item_name}" + (f" — {r.note}" if r.note else ""),
            amount_paise=None,
            status=None,
            actor_label=r.returned_by_label,
            occurred_at=r.created_at,
        ))
    return entries


def _material_request_entries(db: Session, project_id: int) -> list[TransactionEntry]:
    entries = []
    for r in store_service.list_requests(db, project_id):
        if r.status == ReviewStatus.ACCEPTED:
            continue  # already represented by its resulting dispatch
        names = ", ".join(f"{line.quantity}× {line.item_name}" for line in r.lines[:3])
        if len(r.lines) > 3:
            names += f" +{len(r.lines) - 3} more"
        entries.append(TransactionEntry(
            kind="material_request",
            title="Material requested",
            detail=names or None,
            amount_paise=None,
            status=r.status,
            actor_label=r.requested_by_label,
            occurred_at=r.created_at,
        ))
    return entries


def _payment_entries(db: Session, project_id: int) -> list[TransactionEntry]:
    entries = []
    for p in payment_service.for_project(db, project_id):
        entries.append(TransactionEntry(
            kind="payment",
            title="Payment to contractor",
            detail=p.note,
            amount_paise=p.amount_paise,
            status=None,  # payments are recorded directly, no pending/review state
            actor_label=None,
            occurred_at=p.created_at,
        ))
    return entries


def _expense_entries(db: Session, project_id: int) -> list[TransactionEntry]:
    entries = []
    for e in expense_service.list_for_project(db, project_id):
        entries.append(TransactionEntry(
            kind="expense",
            title=e.reason,
            detail=None,
            amount_paise=e.amount_paise,
            status=e.status,
            actor_label=e.requested_by_label,
            occurred_at=e.created_at,
        ))
    return entries


def project_feed(db: Session, project_id: int) -> ProjectTransactionFeed:
    entries = (
        _dispatch_entries(db, project_id)
        + _material_request_entries(db, project_id)
        + _return_entries(db, project_id)
        + _payment_entries(db, project_id)
        + _expense_entries(db, project_id)
    )
    entries.sort(key=lambda e: e.occurred_at, reverse=True)
    return ProjectTransactionFeed(project_id=project_id, entries=entries)
