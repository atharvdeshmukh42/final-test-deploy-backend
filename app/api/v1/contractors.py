from fastapi import APIRouter, Response, status

from app.api.deps import DbSession, Pagination
from app.core.exceptions import DomainError, NotFoundError
from app.crud import contractor as crud
from app.models import Project
from app.reports import contractor_statement, project_statement
from app.schemas.common import Page
from app.schemas.contractor import (
    ContractorCreate,
    ContractorListItem,
    ContractorRead,
    ContractorUpdate,
    to_list_item,
)
from app.schemas.payment import ContractorPaymentRead, PaymentInput
from app.schemas.payout import ContractorPayoutRead
from app.services import payment_service, payout_service, project_service

router = APIRouter(prefix="/contractors", tags=["contractors"])


def _load(db: DbSession, contractor_id: int):
    contractor = crud.get(db, contractor_id)
    if contractor is None:
        raise NotFoundError("Contractor not found.")
    return contractor


@router.get("", response_model=Page[ContractorListItem])
def list_contractors(db: DbSession, page: Pagination) -> Page[ContractorListItem]:
    contractors, total = crud.list_all(db, skip=page.skip, limit=page.limit)
    items = [
        to_list_item(
            c,
            project_count=crud.project_count(db, c.id),
            payout_total_paise=payout_service.contractor_payout(db, c).total_paise,
        )
        for c in contractors
    ]
    return Page[ContractorListItem](items=items, total=total, skip=page.skip, limit=page.limit)


@router.post("", response_model=ContractorRead, status_code=status.HTTP_201_CREATED)
def create_contractor(payload: ContractorCreate, db: DbSession) -> ContractorRead:
    contractor = crud.create(db, **payload.model_dump())
    db.commit()
    db.refresh(contractor)
    return ContractorRead.model_validate(contractor)


@router.get("/{contractor_id}", response_model=ContractorRead)
def read_contractor(contractor_id: int, db: DbSession) -> ContractorRead:
    return ContractorRead.model_validate(_load(db, contractor_id))


@router.patch("/{contractor_id}", response_model=ContractorRead)
def update_contractor(
    contractor_id: int, payload: ContractorUpdate, db: DbSession
) -> ContractorRead:
    contractor = _load(db, contractor_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(contractor, field, value)
    db.commit()
    db.refresh(contractor)
    return ContractorRead.model_validate(contractor)


@router.delete("/{contractor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contractor(contractor_id: int, db: DbSession) -> Response:
    project_service.delete_contractor(db, _load(db, contractor_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{contractor_id}/payout", response_model=ContractorPayoutRead)
def read_contractor_payout(contractor_id: int, db: DbSession) -> ContractorPayoutRead:
    return payout_service.contractor_payout(db, _load(db, contractor_id))


@router.get("/{contractor_id}/payments", response_model=list[ContractorPaymentRead])
def list_payments(contractor_id: int, db: DbSession) -> list[ContractorPaymentRead]:
    _load(db, contractor_id)
    return [
        ContractorPaymentRead.model_validate(p)
        for p in payment_service.history_for(db, contractor_id)
    ]


@router.post(
    "/{contractor_id}/payments",
    response_model=ContractorPaymentRead,
    status_code=status.HTTP_201_CREATED,
)
def record_payment(
    contractor_id: int, payload: PaymentInput, db: DbSession
) -> ContractorPaymentRead:
    _load(db, contractor_id)
    payment = payment_service.record(
        db,
        contractor_id=contractor_id,
        project_id=payload.project_id,
        amount_paise=payload.amount_paise,
        paid_on=payload.paid_on,
        note=payload.note,
    )
    return ContractorPaymentRead.model_validate(payment)


@router.delete(
    "/{contractor_id}/payments/{payment_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_payment(contractor_id: int, payment_id: int, db: DbSession) -> Response:
    _load(db, contractor_id)
    payment_service.delete(db, contractor_id, payment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{contractor_id}/statement.pdf")
def download_statement(
    contractor_id: int, db: DbSession, project_id: int | None = None
) -> Response:
    contractor = _load(db, contractor_id)
    payout = payout_service.contractor_payout(db, contractor)
    payments = payment_service.history_for(db, contractor_id)

    if project_id is not None:
        if not any(p.project_id == project_id for p in payout.projects):
            raise DomainError("That project is not assigned to this contractor.")
        project = db.get(Project, project_id)
        # Scoped to this contractor: on a split project the others' floors are
        # none of their business, and a statement showing them would misstate
        # what is owed.
        pdf = project_statement(
            payout_service.project_payment_view(db, project), contractor_id=contractor_id
        )
        name = f"statement-{contractor_id}-project-{project_id}.pdf"
    else:
        pdf = contractor_statement(contractor, payout, payments)
        name = f"statement-{contractor_id}.pdf"

    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
