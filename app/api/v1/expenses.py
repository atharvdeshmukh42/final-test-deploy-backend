"""Per-project expenses: a site-staff spend request, verified by a reviewer.
Anyone with access to the project (admin/supervisor by role, site staff by
assignment) can submit and view; reviewing needs edit-level access on the
"payment" tool — admin/supervisor/accounts by role default, or whoever an
admin has granted it to for this project (see access_service).
"""

from fastapi import APIRouter, status

from app.api.auth_deps import CurrentUser
from app.api.deps import DbSession
from app.core.exceptions import NotFoundError
from app.crud import project as project_crud
from app.domain.enums import Role
from app.schemas.expense import ExpenseCreate, ExpenseRead, ExpenseReview
from app.services import access_service, expense_service, project_service

router = APIRouter(prefix="/projects/{project_id}/expenses", tags=["expenses"])


def _guard(db: DbSession, actor: CurrentUser, project_id: int) -> None:
    """404s (not 403) for a site-staff member off the project, same as the
    rest of the project reads — an unassigned user can't probe project ids."""
    project = project_crud.get_with_staff(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    if actor.role == Role.SITE_STAFF and not project_service.staff_can_access(project, actor):
        raise NotFoundError("Project not found.")


@router.get("", response_model=list[ExpenseRead])
def list_expenses(project_id: int, db: DbSession, actor: CurrentUser) -> list[ExpenseRead]:
    _guard(db, actor, project_id)
    return expense_service.list_for_project(db, project_id)


@router.post("", response_model=ExpenseRead, status_code=status.HTTP_201_CREATED)
def create_expense(
    project_id: int, payload: ExpenseCreate, db: DbSession, actor: CurrentUser
) -> ExpenseRead:
    _guard(db, actor, project_id)
    return expense_service.create(db, project_id, payload, actor)


@router.post("/{expense_id}/review", response_model=ExpenseRead)
def review_expense(
    project_id: int,
    expense_id: int,
    payload: ExpenseReview,
    db: DbSession,
    actor: CurrentUser,
) -> ExpenseRead:
    if project_crud.get(db, project_id) is None:
        raise NotFoundError("Project not found.")
    access_service.require_edit(db, actor, project_id, "payment")
    return expense_service.review(db, project_id, expense_id, payload, actor)


@router.delete("/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(project_id: int, expense_id: int, db: DbSession, actor: CurrentUser) -> None:
    _guard(db, actor, project_id)
    expense_service.delete(db, project_id, expense_id, actor)
