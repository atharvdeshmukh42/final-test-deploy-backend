from fastapi import APIRouter, status

from app.api.auth_deps import (
    CurrentUser,
    RequireAccountsReview,
    RequireAdmin,
    RequireStoreReview,
    RequireSupervisor,
)
from app.api.deps import DbSession, Pagination
from app.core.exceptions import NotFoundError
from app.crud import project as crud
from app.domain.enums import Role
from app.models import User
from app.domain.enums import AssignmentScope
from app.schemas.access import (
    ProjectAccessRead,
    StaffAccessCandidate,
    StaffAccessList,
    StaffAccessRow,
    StaffAccessUpdate,
)
from app.schemas.assignment import (
    AssignmentInput,
    AssignmentUpdate,
    HandoverPreview,
    HandoverRead,
    ProjectAssignmentsRead,
)
from app.schemas.common import Page
from app.schemas.event import ItemEventRead
from app.schemas.mortise_lock import (
    MortiseLockTypeCreate,
    MortiseLockTypeRead,
    MortiseLockTypeUpdate,
)
from app.schemas.payout import AccountsProjectSummary, ProjectPaymentView, ProjectPayoutRead
from app.schemas.store import StoreProjectSummary
from app.schemas.transaction import ProjectTransactionFeed
from app.schemas.project import (
    ContactListUpdate,
    ContactRead,
    ContractorAssign,
    ProjectCreate,
    ProjectRead,
    ProjectStaffRead,
    ProjectStructure,
    ProjectSummary,
    ProjectUpdate,
    StaffAssign,
    StaffRef,
)
from app.schemas.rate import RateCardRead, RateCardUpdate
from app.schemas.specification import SpecificationCardRead, SpecificationCardUpdate
from app.schemas.standard_frame import StandardFrameCardRead, StandardFrameCardUpdate
from app.schemas.tolerance import ToleranceCardRead, ToleranceCardUpdate
from app.services import (
    access_service,
    assignment_service,
    event_service,
    mortise_lock_service,
    payout_service,
    production_service,
    project_service,
    rate_service,
    specification_service,
    standard_frame_service,
    store_service,
    tolerance_service,
    transaction_service,
)

# read_router: any signed-in role, nothing but reads project data (including
# reading a caller's own effective tool access).
# tool_router: any signed-in role reaches the function, but each endpoint
# calls access_service.require_view/require_edit itself — admin always
# passes, everyone else's level is their role default unless an admin has
# overridden it for this project (see access_service).
# write_router: supervisor + admin only (mounted that way in router.py) —
# org-structure actions (staff assignment, contractor linkage) that aren't
# part of the per-person tool grants, plus project creation and deletion.
read_router = APIRouter(prefix="/projects", tags=["projects"])
tool_router = APIRouter(prefix="/projects", tags=["projects"])
write_router = APIRouter(prefix="/projects", tags=["projects"])


def _load(db: DbSession, project_id: int):
    project = crud.get(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    return project


def _load_for_reader(db: DbSession, project_id: int, user: User):
    """Load a project, but hide it from site staff who aren't assigned to it.

    A missing project and a forbidden one both return 404 so an unassigned
    site-staff member can't probe which project ids exist.
    """
    project = crud.get_with_structure(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    if user.role == Role.SITE_STAFF and not project_service.staff_can_access(project, user):
        raise NotFoundError("Project not found.")
    return project


@read_router.get("", response_model=Page[ProjectRead])
def list_projects(db: DbSession, page: Pagination, user: CurrentUser) -> Page[ProjectRead]:
    # Site staff see only the projects they're assigned to.
    staff_filter = user.id if user.role == Role.SITE_STAFF else None
    projects, total = crud.list_page(
        db, skip=page.skip, limit=page.limit, staff_user_id=staff_filter
    )
    # A project can be split between contractors; `contractor` alone is just
    # the default, so the card would name one firm out of three.
    counts = assignment_service.contractor_counts(db, [p.id for p in projects])
    items = []
    for project in projects:
        read = ProjectRead.model_validate(project)
        read.contractor_count = counts.get(project.id, 0)
        items.append(read)
    return Page[ProjectRead](items=items, total=total, skip=page.skip, limit=page.limit)


@write_router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: DbSession) -> ProjectRead:
    project = crud.create(db, name=payload.name, customer_name=payload.customer_name)
    db.commit()
    db.refresh(project)
    return ProjectRead.model_validate(project)


# --- landing pages for the two back-office roles: every project at a glance.
# Registered before "/{project_id}" so these static paths aren't swallowed by
# it. Hard role gate (not a per-project tool) — these are portfolio views.


@read_router.get("/store-summary", response_model=list[StoreProjectSummary])
def list_store_summary(db: DbSession, actor: RequireStoreReview) -> list[StoreProjectSummary]:
    return store_service.all_projects_summary(db)


@read_router.get("/accounts-summary", response_model=list[AccountsProjectSummary])
def list_accounts_summary(
    db: DbSession, actor: RequireAccountsReview
) -> list[AccountsProjectSummary]:
    return payout_service.all_projects_summary(db)


@read_router.get("/{project_id}", response_model=ProjectRead)
def read_project(project_id: int, db: DbSession, user: CurrentUser) -> ProjectRead:
    return ProjectRead.model_validate(_load_for_reader(db, project_id, user))


@read_router.get("/{project_id}/summary", response_model=ProjectSummary)
def read_project_summary(project_id: int, db: DbSession, user: CurrentUser) -> ProjectSummary:
    return project_service.build_summary(_load_for_reader(db, project_id, user))


@read_router.get("/{project_id}/structure", response_model=ProjectStructure)
def read_project_structure(
    project_id: int, db: DbSession, user: CurrentUser
) -> ProjectStructure:
    return ProjectStructure.model_validate(_load_for_reader(db, project_id, user))


@read_router.get("/{project_id}/activity", response_model=list[ItemEventRead])
def read_project_activity(
    project_id: int, db: DbSession, user: CurrentUser, limit: int = 60
) -> list[ItemEventRead]:
    """The project's recent history feed. 404 for site staff not on the project."""
    _load_for_reader(db, project_id, user)
    limit = max(1, min(limit, 200))
    return [
        ItemEventRead.model_validate(e)
        for e in event_service.project_feed(db, project_id, limit=limit)
    ]


@read_router.get("/{project_id}/transactions", response_model=ProjectTransactionFeed)
def read_project_transactions(
    project_id: int, db: DbSession, user: CurrentUser
) -> ProjectTransactionFeed:
    """Dispatches, open material requests, payments and expenses, merged into
    one summarized timeline. Same visibility as the activity feed — any
    project member, 404 for site staff not on the project."""
    _load_for_reader(db, project_id, user)
    return transaction_service.project_feed(db, project_id)


@read_router.get("/{project_id}/tolerances", response_model=ToleranceCardRead)
def read_tolerances(project_id: int, db: DbSession, user: CurrentUser) -> ToleranceCardRead:
    _load_for_reader(db, project_id, user)
    return tolerance_service.read_card(db, project_id)


@read_router.get("/{project_id}/standard-frames", response_model=StandardFrameCardRead)
def read_standard_frames(
    project_id: int, db: DbSession, user: CurrentUser
) -> StandardFrameCardRead:
    _load_for_reader(db, project_id, user)
    return standard_frame_service.read_card(db, project_id)


@read_router.get("/{project_id}/my-access", response_model=ProjectAccessRead)
def read_my_access(project_id: int, db: DbSession, user: CurrentUser) -> ProjectAccessRead:
    """Which of this project's tools the calling user can use, and at what
    level — resolved from any admin override plus their role's default."""
    _load_for_reader(db, project_id, user)
    return ProjectAccessRead.model_validate(access_service.my_access(db, user, project_id))


# --- staff & access: admin + supervisor assign, admin alone grants tools -----


@write_router.get("/{project_id}/staff", response_model=ProjectStaffRead)
def read_project_staff(
    project_id: int, db: DbSession, actor: RequireSupervisor
) -> ProjectStaffRead:
    project = crud.get_with_staff(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    return project_service.read_staff(db, actor, project)


@write_router.put("/{project_id}/staff", response_model=ProjectStaffRead)
def set_project_staff(
    project_id: int, payload: StaffAssign, db: DbSession, actor: RequireSupervisor
) -> ProjectStaffRead:
    project = crud.get_with_staff(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    project = project_service.set_staff(db, actor, project, payload.user_ids)
    return project_service.read_staff(db, actor, project)


@write_router.get("/{project_id}/staff-access", response_model=StaffAccessList)
def read_staff_access(project_id: int, db: DbSession, actor: RequireAdmin) -> StaffAccessList:
    """Only people who already have a project-specific override — not the
    full portfolio roster — plus a candidate list of who else could be
    added. See access_service.access_rows / override_candidates."""
    project = crud.get_with_staff(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    rows = access_service.access_rows(db, project)
    candidates = access_service.override_candidates(db, project)
    return StaffAccessList(
        rows=[
            StaffAccessRow(
                user=StaffRef.model_validate(u),
                role=u.role,
                access=ProjectAccessRead.model_validate(
                    access_service.my_access(db, u, project_id)
                ),
            )
            for u, _access in rows
        ],
        candidates=[
            StaffAccessCandidate(user=StaffRef.model_validate(u), role=u.role) for u in candidates
        ],
    )


@write_router.patch("/{project_id}/staff-access/{user_id}", response_model=StaffAccessRow)
def update_staff_access(
    project_id: int,
    user_id: int,
    payload: StaffAccessUpdate,
    db: DbSession,
    actor: RequireAdmin,
) -> StaffAccessRow:
    """Also how a new override gets created in the first place — the
    frontend's "add an override" picker calls this with an empty body,
    which just creates the row (everything still falls back to the role
    default until a field is actually set)."""
    project = crud.get_with_staff(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    target = db.get(User, user_id)
    if target is None or target.role == Role.ADMIN:
        raise NotFoundError("This user can't be granted a project-specific access override.")
    if target.role == Role.SITE_STAFF and user_id not in {u.id for u in project.staff}:
        raise NotFoundError("This user is not assigned to the project as site staff.")
    access_service.update_access(db, project_id, user_id, payload.model_dump(exclude_unset=True))
    return StaffAccessRow(
        user=StaffRef.model_validate(target),
        role=target.role,
        access=ProjectAccessRead.model_validate(access_service.my_access(db, target, project_id)),
    )


@write_router.delete(
    "/{project_id}/staff-access/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_staff_access(
    project_id: int, user_id: int, db: DbSession, actor: RequireAdmin
) -> None:
    """Drops the override entirely — the person goes back to running purely
    on their role's default, with no row and no trace in the overrides
    list."""
    access_service.remove_access(db, project_id, user_id)


@write_router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, db: DbSession, actor: RequireAdmin) -> None:
    """Admin only — stricter than the rest of write_router (supervisor+admin).
    High-blast-radius action: the frontend requires typing the project name
    before this is ever called."""
    project_service.delete_project(db, _load(db, project_id))


@write_router.put("/{project_id}/contractor", response_model=ProjectRead)
def assign_contractor(
    project_id: int, payload: ContractorAssign, db: DbSession, actor: CurrentUser
) -> ProjectRead:
    """Set the project-wide default contractor — who covers every floor and
    flat that hasn't been assigned to somebody else. Goes through the same
    reconcile path as a floor/flat change so a mid-project switch still freezes
    the outgoing contractor's earnings."""
    _load(db, project_id)
    assignment_service.reconcile(
        db,
        project_id,
        [AssignmentInput(scope=AssignmentScope.PROJECT, contractor_id=payload.contractor_id)],
        actor=actor,
        capture_handover=payload.capture_handover,
    )
    return ProjectRead.model_validate(_load(db, project_id))


@read_router.get("/{project_id}/assignments", response_model=ProjectAssignmentsRead)
def read_assignments(
    project_id: int, db: DbSession, user: CurrentUser
) -> ProjectAssignmentsRead:
    """Which contractor covers which floor and flat, with the effective holder
    resolved per flat so the client never repeats the precedence rules."""
    _load_for_reader(db, project_id, user)
    return assignment_service.read_assignments(db, project_id)


@write_router.put("/{project_id}/assignments", response_model=ProjectAssignmentsRead)
def update_assignments(
    project_id: int, payload: AssignmentUpdate, db: DbSession, actor: CurrentUser
) -> ProjectAssignmentsRead:
    """Split a project between contractors, floor-wise or flat-wise.

    Applied as one batch in one transaction. Unless `capture_handover` is
    turned off, any outgoing contractor's earnings on the affected items are
    frozen first — see assignment_service.
    """
    _load(db, project_id)
    return assignment_service.reconcile(
        db,
        project_id,
        payload.assignments,
        actor=actor,
        capture_handover=payload.capture_handover,
        note=payload.note,
    )


@write_router.post("/{project_id}/assignments/preview", response_model=HandoverPreview)
def preview_assignments(
    project_id: int, payload: AssignmentUpdate, db: DbSession, actor: CurrentUser
) -> HandoverPreview:
    """What these assignments would freeze, without applying them — so the
    confirm dialog can name the amount before anyone commits to it."""
    _load(db, project_id)
    return HandoverPreview(
        frozen_paise=assignment_service.preview(db, project_id, payload.assignments)
    )


@read_router.get("/{project_id}/handovers", response_model=list[HandoverRead])
def read_handovers(project_id: int, db: DbSession, user: CurrentUser) -> list[HandoverRead]:
    """The project's handover history: what moved, between whom, and what was
    frozen at each one."""
    _load_for_reader(db, project_id, user)
    return assignment_service.read_handovers(db, project_id)


@write_router.put("/{project_id}/standard-frames", response_model=StandardFrameCardRead)
def update_standard_frames(
    project_id: int, payload: StandardFrameCardUpdate, db: DbSession
) -> StandardFrameCardRead:
    _load(db, project_id)
    return standard_frame_service.update_card(db, project_id, payload.standard_frames)


# --- project tools: admin + supervisor by role, or a site-staff member with an
# explicit per-project grant (access_service). Each endpoint checks its own
# tool so a grant for one (e.g. rates) never implies another (e.g. payment). --


@tool_router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: int, payload: ProjectUpdate, db: DbSession, actor: CurrentUser
) -> ProjectRead:
    access_service.require_edit(db, actor, project_id, "project")
    project = _load(db, project_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    db.commit()
    db.refresh(project)
    return ProjectRead.model_validate(project)


@tool_router.put("/{project_id}/contacts", response_model=list[ContactRead])
def update_contacts(
    project_id: int, payload: ContactListUpdate, db: DbSession, actor: CurrentUser
) -> list[ContactRead]:
    access_service.require_edit(db, actor, project_id, "project")
    project = _load(db, project_id)
    return project_service.update_contacts(db, project, payload.contacts)


@read_router.get("/{project_id}/specifications", response_model=SpecificationCardRead)
def read_specifications(
    project_id: int, db: DbSession, user: CurrentUser
) -> SpecificationCardRead:
    _load_for_reader(db, project_id, user)
    return specification_service.read_card(db, project_id)


@tool_router.put("/{project_id}/specifications", response_model=SpecificationCardRead)
def update_specifications(
    project_id: int, payload: SpecificationCardUpdate, db: DbSession, actor: CurrentUser
) -> SpecificationCardRead:
    access_service.require_edit(db, actor, project_id, "specifications")
    _load(db, project_id)
    return specification_service.update_card(
        db, project_id, payload.door_specs, payload.frame_specs
    )


@tool_router.get("/{project_id}/rates", response_model=RateCardRead)
def read_rates(
    project_id: int, db: DbSession, actor: CurrentUser, contractor_id: int | None = None
) -> RateCardRead:
    """The project's default rate card, or — with `contractor_id` — that
    contractor's effective card (their negotiated prices over the default)."""
    access_service.require_view(db, actor, project_id, "rates")
    _load(db, project_id)
    return rate_service.read_card(db, project_id, contractor_id)


@tool_router.put("/{project_id}/rates", response_model=RateCardRead)
def update_rates(
    project_id: int,
    payload: RateCardUpdate,
    db: DbSession,
    actor: CurrentUser,
    contractor_id: int | None = None,
) -> RateCardRead:
    """Write the default card, or one contractor's overrides. An override only
    carries prices — whether a door type needs polish or a mortise lock is set
    on the default card and inherited."""
    access_service.require_edit(db, actor, project_id, "rates")
    _load(db, project_id)
    return rate_service.update_card(db, project_id, payload.rates, contractor_id)


@tool_router.get("/{project_id}/payout", response_model=ProjectPayoutRead)
def read_project_payout(
    project_id: int, db: DbSession, actor: CurrentUser, contractor_id: int | None = None
) -> ProjectPayoutRead:
    """The rate card valued at today's progress. Every item by default, each
    priced under its own holder's card; narrowed to one contractor's items
    with `contractor_id`."""
    access_service.require_view(db, actor, project_id, "rates")
    _load(db, project_id)
    return payout_service.project_payout(db, project_id, contractor_id)


@tool_router.put("/{project_id}/tolerances", response_model=ToleranceCardRead)
def update_tolerances(
    project_id: int, payload: ToleranceCardUpdate, db: DbSession, actor: CurrentUser
) -> ToleranceCardRead:
    access_service.require_edit(db, actor, project_id, "tolerances")
    _load(db, project_id)
    return tolerance_service.update_card(db, project_id, payload.tolerances)


@tool_router.get("/{project_id}/mortise-locks", response_model=list[MortiseLockTypeRead])
def read_mortise_locks(
    project_id: int, db: DbSession, actor: CurrentUser
) -> list[MortiseLockTypeRead]:
    access_service.require_view(db, actor, project_id, "mortise_locks")
    _load(db, project_id)
    return mortise_lock_service.list_for_project(db, project_id)


@tool_router.post(
    "/{project_id}/mortise-locks",
    response_model=MortiseLockTypeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_mortise_lock(
    project_id: int, payload: MortiseLockTypeCreate, db: DbSession, actor: CurrentUser
) -> MortiseLockTypeRead:
    access_service.require_edit(db, actor, project_id, "mortise_locks")
    _load(db, project_id)
    return mortise_lock_service.create(db, project_id, payload)


@tool_router.patch("/{project_id}/mortise-locks/{lock_id}", response_model=MortiseLockTypeRead)
def update_mortise_lock(
    project_id: int,
    lock_id: int,
    payload: MortiseLockTypeUpdate,
    db: DbSession,
    actor: CurrentUser,
) -> MortiseLockTypeRead:
    access_service.require_edit(db, actor, project_id, "mortise_locks")
    _load(db, project_id)
    return mortise_lock_service.update(db, project_id, lock_id, payload)


@tool_router.delete("/{project_id}/mortise-locks/{lock_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mortise_lock(project_id: int, lock_id: int, db: DbSession, actor: CurrentUser) -> None:
    access_service.require_edit(db, actor, project_id, "mortise_locks")
    _load(db, project_id)
    mortise_lock_service.delete(db, project_id, lock_id)


@tool_router.get("/{project_id}/payment", response_model=ProjectPaymentView)
def read_project_payment(
    project_id: int, db: DbSession, actor: CurrentUser
) -> ProjectPaymentView:
    access_service.require_view(db, actor, project_id, "payment")
    return payout_service.project_payment_view(db, _load(db, project_id))


@tool_router.post("/{project_id}/release-retention", response_model=ProjectPaymentView)
def release_retention(
    project_id: int, db: DbSession, actor: CurrentUser, contractor_id: int | None = None
) -> ProjectPaymentView:
    """Release the held-back retention. Project-wide by default; with
    `contractor_id`, only on the items that contractor holds — retention is
    settled per contractor, and one finishing their floors shouldn't release
    another's."""
    access_service.require_edit(db, actor, project_id, "payment")
    project = _load(db, project_id)
    production_service.release_retention(db, project_id, contractor_id)
    return payout_service.project_payment_view(db, project)
