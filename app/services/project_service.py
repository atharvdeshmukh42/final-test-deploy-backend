"""Assemble the project-view summary and handle project config writes."""

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.domain.enums import ItemKind, ItemStage, ItemStatus, Phase, Role
from app.domain.installation import (
    SUBTASKS_BY_KIND,
    is_delivered,
    is_measured,
    item_stage,
    progress_pct,
)
from app.models import Contractor, Project, ProjectContact, ProjectStaffAccess, User
from app.schemas.project import (
    ContactInput,
    ContactRead,
    PhaseCount,
    ProjectStaffRead,
    ProjectSummary,
    StaffRef,
    StageCount,
    StatusCount,
)
from app.services import assignment_service, user_service

# Funnel rungs shown on the dashboard: the on-site fitting steps only. Handover
# is its own lifecycle stage (see ItemStage) and retention is a payout holdback
# — neither belongs in this funnel.
_STAGE_FIELDS: dict[ItemKind, tuple[tuple[str, str], ...]] = {
    kind: tuple((t.field, t.label) for t in tasks if t.group == "phase1")
    for kind, tasks in SUBTASKS_BY_KIND.items()
}


def build_summary(project: Project) -> ProjectSummary:
    """From a project loaded with its full structure (crud.get_with_structure)."""
    doors = 0
    frames = 0
    flagged = 0
    completed = 0
    dispatched = 0
    measured = 0
    not_dispatched = 0
    handover = 0
    needs_replacement = 0
    flats = 0
    progress_sum = 0
    phase_counts: dict[str, int] = {p.value: 0 for p in Phase}
    status_counts: dict[str, int] = {s.value: 0 for s in ItemStatus}
    # kind -> field -> count done. Totals come from the doors/frames tallies.
    stage_done: dict[ItemKind, dict[str, int]] = {
        kind: dict.fromkeys((f for f, _ in fields), 0)
        for kind, fields in _STAGE_FIELDS.items()
    }

    for floor in project.floors:
        for flat in floor.flats:
            flats += 1
            for door in flat.doors:
                doors += 1
                progress_sum += progress_pct(door, ItemKind.DOOR)
                _tally(door, phase_counts, status_counts, stage_done[ItemKind.DOOR])
                flagged += bool(door.pending_reasons_builder or door.pending_reasons_carpenter)
                completed += door.status == ItemStatus.CHECKED_DONE
                dispatched += is_delivered(door)
                measured += is_measured(door)
                stage = item_stage(door)
                not_dispatched += stage == ItemStage.NOT_DISPATCHED
                handover += stage == ItemStage.HANDOVER
                needs_replacement += stage == ItemStage.NEEDS_REPLACEMENT
            for frame in flat.frames:
                frames += 1
                progress_sum += progress_pct(frame, ItemKind.FRAME)
                _tally(frame, phase_counts, status_counts, stage_done[ItemKind.FRAME])
                flagged += bool(frame.pending_reasons_builder or frame.pending_reasons_carpenter)
                completed += frame.status == ItemStatus.CHECKED_DONE
                dispatched += is_delivered(frame)
                measured += is_measured(frame)
                stage = item_stage(frame)
                not_dispatched += stage == ItemStage.NOT_DISPATCHED
                handover += stage == ItemStage.HANDOVER
                needs_replacement += stage == ItemStage.NEEDS_REPLACEMENT

    items = doors + frames
    totals = {ItemKind.DOOR: doors, ItemKind.FRAME: frames}
    stages = [
        StageCount(kind=kind.value, field=field, label=label, done=stage_done[kind][field],
                   total=totals[kind])
        for kind, fields in _STAGE_FIELDS.items()
        for field, label in fields
    ]
    return ProjectSummary(
        id=project.id,
        name=project.name,
        customer_name=project.customer_name,
        created_at=project.created_at,
        contractor_id=project.contractor_id,
        contractor=project.contractor,
        location=project.location,
        address=project.address,
        phone=project.phone,
        map_link=project.map_link,
        default_polish_price_paise=project.default_polish_price_paise,
        default_mortise_price_paise=project.default_mortise_price_paise,
        contacts=[ContactRead.model_validate(c) for c in project.contacts],
        floors_count=len(project.floors),
        flats_count=flats,
        doors_count=doors,
        frames_count=frames,
        items_count=items,
        flagged_count=flagged,
        completed_count=completed,
        dispatched_count=dispatched,
        measured_count=measured,
        not_dispatched_count=not_dispatched,
        handover_count=handover,
        needs_replacement_count=needs_replacement,
        overall_progress_pct=round(progress_sum / items) if items else 0,
        by_phase=[PhaseCount(phase=p, count=n) for p, n in phase_counts.items()],
        by_status=[StatusCount(status=s, count=n) for s, n in status_counts.items()],
        install_stages=stages,
    )


def _tally(
    item: object,
    phase_counts: dict[str, int],
    status_counts: dict[str, int],
    stage_done: dict[str, int],
) -> None:
    phase = getattr(item, "phase", None) or Phase.MEASUREMENT.value
    if phase in phase_counts:
        phase_counts[phase] += 1
    status = getattr(item, "status", None) or ItemStatus.PENDING.value
    if status in status_counts:
        status_counts[status] += 1
    for field in stage_done:
        if getattr(item, field, False):
            stage_done[field] += 1


def assign_contractor(db: Session, project: Project, contractor_id: int | None) -> Project:
    if contractor_id is not None and db.get(Contractor, contractor_id) is None:
        raise NotFoundError("Contractor not found.")
    project.contractor_id = contractor_id
    db.commit()
    db.refresh(project)
    return project


def delete_contractor(db: Session, contractor: Contractor) -> None:
    """Blocked while anything still points at them, so payouts never lose their
    subject. That is wider than "assigned to a project": frozen earnings, a
    payment history and a negotiated rate card all outlive the assignment
    itself, and each would be orphaned by a delete."""
    reasons = assignment_service.blocking_reasons(db, contractor.id)
    if reasons:
        raise ConflictError(
            f"This contractor {_join(reasons)}. "
            "Reassign that work and clear their ledger before deleting."
        )
    db.delete(contractor)
    db.commit()


def _join(reasons: list[str]) -> str:
    if len(reasons) == 1:
        return reasons[0]
    return f"{', '.join(reasons[:-1])} and {reasons[-1]}"


def _staff_ref(user: User) -> StaffRef:
    return StaffRef(id=user.id, full_name=user.full_name, username=user.username)


def read_staff(db: Session, actor: User, project: Project) -> ProjectStaffRead:
    assigned = [u for u in project.staff if u.role == Role.SITE_STAFF]
    available = user_service.assignable_staff(db, actor)
    return ProjectStaffRead(
        assigned=[_staff_ref(u) for u in assigned],
        available=[_staff_ref(u) for u in available],
    )


def set_staff(db: Session, actor: User, project: Project, user_ids: list[int]) -> Project:
    """Reconcile a project's site staff, but only within the actor's own scope.

    A supervisor sends the ids of their own staff who should be on the project;
    anyone the admin (or another supervisor) assigned outside that scope is left
    untouched, so one supervisor's edit never wipes another's assignments.

    Also keeps `project_staff_access` in sync: newly-added staff get a grant
    row with send_to_production explicitly on (everything else stays
    unset — the role default, locked down, until an admin opens something up
    from the People & Access page); anyone removed has their grant row
    deleted rather than left stale for if they're ever re-added.
    """
    assignable = {u.id: u for u in user_service.assignable_staff(db, actor)}
    requested = set(user_ids)
    unknown = requested - assignable.keys()
    if unknown:
        raise NotFoundError("One or more users are not staff you can assign.")

    current = {u.id: u for u in project.staff}
    keep_outside_scope = [u for uid, u in current.items() if uid not in assignable]
    within_scope = [assignable[uid] for uid in requested]
    project.staff = keep_outside_scope + within_scope

    added = requested - current.keys()
    for user_id in added:
        db.add(
            ProjectStaffAccess(
                project_id=project.id, user_id=user_id, can_send_to_production=True
            )
        )

    removed = (current.keys() & assignable.keys()) - requested
    for user_id in removed:
        access = db.get(ProjectStaffAccess, (project.id, user_id))
        if access is not None:
            db.delete(access)

    db.commit()
    db.refresh(project)
    return project


def update_contacts(db: Session, project: Project, contacts: list[ContactInput]) -> list[ContactRead]:
    """Full-replace: the given list becomes the project's entire contact set."""
    project.contacts = [
        ProjectContact(name=c.name, phone=c.phone, sort_order=i)
        for i, c in enumerate(contacts)
    ]
    db.commit()
    db.refresh(project)
    return [ContactRead.model_validate(c) for c in project.contacts]


def delete_project(db: Session, project: Project) -> None:
    """Hard delete. Must go through the ORM (not a bulk/raw delete) — Floor has
    no DB-level ondelete on project_id, so cascading floors -> flats ->
    doors/frames relies on Project.floors' `cascade="all, delete-orphan"`.
    Everything else (rates, tolerances, standard frames, payments, mortise
    locks, project_staff, project_staff_access) has ondelete="CASCADE" at the
    DB level and cleans up either way."""
    db.delete(project)
    db.commit()


def staff_can_access(project: Project, user: User) -> bool:
    """A site-staff member may only touch projects they're assigned to."""
    return any(u.id == user.id for u in project.staff)
