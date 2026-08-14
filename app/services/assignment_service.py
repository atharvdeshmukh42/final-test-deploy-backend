"""Who is contracted to build which part of a project, and handing that over.

A project can be split between several contractors. The split lives on the
structure itself — `projects.contractor_id` is the default, `floors` and
`flats` each carry an optional override — so an item's contractor is whichever
assignment sits closest to it (domain.assignment.holder_of).

The part that needs care is **changing** an assignment. Payout is computed live
from the current checklist, so re-pointing a half-finished floor at a new
contractor would hand them everything the last one earned on it. `reconcile`
therefore freezes the outgoing contractor's share first, as an
ItemEarningCredit per affected item, and only then moves the assignment.

Owns its transaction: one commit per call, as with every other service here.
"""

from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import DomainError, NotFoundError
from app.domain.assignment import handover_increment, holder_of
from app.domain.enums import AssignmentScope, ItemKind
from app.domain.installation import progress_pct
from app.models import (
    Contractor,
    ContractorHandover,
    ContractorPayment,
    Flat,
    Floor,
    ItemEarningCredit,
    Project,
    ProjectRate,
    User,
)
from app.schemas.assignment import (
    AssignmentInput,
    AssignmentRead,
    FlatAssignmentRead,
    FloorAssignmentRead,
    HandoverCreditRead,
    HandoverRead,
    ProjectAssignmentsRead,
)
from app.services import rate_service


@dataclass(frozen=True)
class _Target:
    """One resolved assignment target: the row that carries the contractor
    column, plus who holds it now and which items it covers."""

    scope: AssignmentScope
    label: str
    row: Project | Floor | Flat
    flats: list[Flat]


def _structure(db: Session, project_id: int) -> Project:
    project = db.scalars(
        select(Project)
        .where(Project.id == project_id)
        .options(
            selectinload(Project.floors).selectinload(Floor.flats).selectinload(Flat.doors),
            selectinload(Project.floors).selectinload(Floor.flats).selectinload(Flat.frames),
        )
    ).one_or_none()
    if project is None:
        raise NotFoundError("Project not found.")
    return project


def _resolve(project: Project, assignment: AssignmentInput) -> _Target:
    if assignment.scope is AssignmentScope.PROJECT:
        return _Target(
            scope=AssignmentScope.PROJECT,
            label="Whole project",
            row=project,
            flats=[flat for floor in project.floors for flat in floor.flats],
        )

    if assignment.scope is AssignmentScope.FLOOR:
        floor = next((f for f in project.floors if f.id == assignment.floor_id), None)
        if floor is None:
            raise NotFoundError("That floor is not part of this project.")
        return _Target(
            scope=AssignmentScope.FLOOR,
            label=f"Floor {floor.floor_number}" if floor.floor_number else f"Floor #{floor.id}",
            row=floor,
            flats=list(floor.flats),
        )

    flat = next(
        (f for floor in project.floors for f in floor.flats if f.id == assignment.flat_id), None
    )
    if flat is None:
        raise NotFoundError("That flat is not part of this project.")
    return _Target(
        scope=AssignmentScope.FLAT,
        label=f"Flat {flat.flat_number}" if flat.flat_number else f"Flat #{flat.id}",
        row=flat,
        flats=[flat],
    )


def _holder_of_flat(project: Project, floor: Floor, flat: Flat) -> int | None:
    return holder_of(flat.contractor_id, floor.contractor_id, project.contractor_id)


def _floor_of(project: Project, flat: Flat) -> Floor:
    return next(floor for floor in project.floors if floor.id == flat.floor_id)


def _item_label(floor: Floor, flat: Flat, item: object, kind: ItemKind) -> str:
    type_code = getattr(item, "door_type" if kind is ItemKind.DOOR else "frame_type", None)
    return f"{type_code or kind.value.title()} · Flat {flat.flat_number or flat.id}"[:120]


# --- reads -----------------------------------------------------------------


def project_ids_for(db: Session, contractor_id: int) -> set[int]:
    """Every project this contractor is on: holding a scope at any level, or
    credited for work they've since handed on, or already paid something.

    Broader than "currently assigned" on purpose — a contractor who left
    half-way still has a balance to settle, and dropping them off the list
    would hide it.
    """
    from_project = select(Project.id).where(Project.contractor_id == contractor_id)
    from_floor = (
        select(Floor.project_id).join(Project, Floor.project_id == Project.id)
        .where(Floor.contractor_id == contractor_id)
    )
    from_flat = (
        select(Floor.project_id)
        .join(Flat, Flat.floor_id == Floor.id)
        .where(Flat.contractor_id == contractor_id)
    )
    from_credit = select(ItemEarningCredit.project_id).where(
        ItemEarningCredit.contractor_id == contractor_id
    )
    from_payment = select(ContractorPayment.project_id).where(
        ContractorPayment.contractor_id == contractor_id
    )

    ids: set[int] = set()
    for stmt in (from_project, from_floor, from_flat, from_credit, from_payment):
        ids.update(pid for pid in db.scalars(stmt) if pid is not None)
    return ids


def contractor_counts(db: Session, project_ids: list[int]) -> dict[int, int]:
    """project_id -> how many distinct contractors are working it.

    Three grouped queries for a whole page of projects rather than resolving
    every flat: the project list only needs to know whether to say one name or
    "and 2 more".
    """
    if not project_ids:
        return {}

    found: dict[int, set[int]] = {pid: set() for pid in project_ids}
    for pid, cid in db.execute(
        select(Project.id, Project.contractor_id).where(
            Project.id.in_(project_ids), Project.contractor_id.is_not(None)
        )
    ):
        found[pid].add(cid)
    for pid, cid in db.execute(
        select(Floor.project_id, Floor.contractor_id).where(
            Floor.project_id.in_(project_ids), Floor.contractor_id.is_not(None)
        )
    ):
        found[pid].add(cid)
    for pid, cid in db.execute(
        select(Floor.project_id, Flat.contractor_id)
        .join(Flat, Flat.floor_id == Floor.id)
        .where(Floor.project_id.in_(project_ids), Flat.contractor_id.is_not(None))
    ):
        found[pid].add(cid)

    return {pid: len(ids) for pid, ids in found.items()}


def is_on_project(db: Session, project_id: int, contractor_id: int) -> bool:
    """Whether money may be moved between this contractor and this project."""
    return project_id in project_ids_for(db, contractor_id)


def _scope_parts(project: Project, contractor_id: int) -> list[str]:
    """Human labels for everything this contractor holds on a project."""
    if project.contractor_id == contractor_id:
        # The default covers everything not overridden away from them; naming
        # each remaining floor would be noise.
        return ["Whole project"]

    parts = [
        f"Floor {floor.floor_number or floor.id}"
        for floor in project.floors
        if floor.contractor_id == contractor_id
    ]
    parts += [
        f"Flat {flat.flat_number or flat.id}"
        for floor in project.floors
        for flat in floor.flats
        if flat.contractor_id == contractor_id
    ]
    return parts


def scope_label(db: Session, project: Project, contractor_id: int) -> str | None:
    """One short line describing a contractor's share of a project.

    Past the third named part it counts instead, so a contractor holding
    twenty flats doesn't produce a twenty-item string in a table cell.
    """
    parts = _scope_parts(project, contractor_id)
    if not parts:
        # No live assignment: they were here, handed it on, and are still owed.
        return "Handed over" if _has_credits(db, project.id, contractor_id) else None
    if len(parts) <= 3:
        return ", ".join(parts)
    return f"{', '.join(parts[:3])} +{len(parts) - 3} more"


def _has_credits(db: Session, project_id: int, contractor_id: int) -> bool:
    return db.scalar(
        select(ItemEarningCredit.id)
        .where(
            ItemEarningCredit.project_id == project_id,
            ItemEarningCredit.contractor_id == contractor_id,
        )
        .limit(1)
    ) is not None


def read_assignments(db: Session, project_id: int) -> ProjectAssignmentsRead:
    """The project's split, floor by floor and flat by flat, with each item's
    effective contractor resolved so the UI never has to repeat the rules."""
    project = _structure(db, project_id)
    contractor_ids = {project.contractor_id} if project.contractor_id else set()
    contractor_ids |= {f.contractor_id for f in project.floors if f.contractor_id}
    contractor_ids |= {
        flat.contractor_id
        for floor in project.floors
        for flat in floor.flats
        if flat.contractor_id
    }
    names = {
        c.id: c.name
        for c in db.scalars(select(Contractor).where(Contractor.id.in_(contractor_ids)))
    } if contractor_ids else {}

    floors = []
    for floor in project.floors:
        flats = [
            FlatAssignmentRead(
                flat_id=flat.id,
                flat_number=flat.flat_number,
                contractor_id=flat.contractor_id,
                contractor_name=names.get(flat.contractor_id) if flat.contractor_id else None,
                effective_contractor_id=_holder_of_flat(project, floor, flat),
                effective_contractor_name=names.get(
                    _holder_of_flat(project, floor, flat) or -1
                ),
                item_count=len(flat.doors) + len(flat.frames),
            )
            for flat in floor.flats
        ]
        floors.append(
            FloorAssignmentRead(
                floor_id=floor.id,
                floor_number=floor.floor_number,
                contractor_id=floor.contractor_id,
                contractor_name=names.get(floor.contractor_id) if floor.contractor_id else None,
                effective_contractor_id=holder_of(
                    None, floor.contractor_id, project.contractor_id
                ),
                flats=flats,
            )
        )

    return ProjectAssignmentsRead(
        project_id=project.id,
        default_contractor_id=project.contractor_id,
        default_contractor_name=(
            names.get(project.contractor_id) if project.contractor_id else None
        ),
        floors=floors,
    )


def read_handovers(db: Session, project_id: int) -> list[HandoverRead]:
    """The project's handover history, newest first."""
    handovers = list(
        db.scalars(
            select(ContractorHandover)
            .where(ContractorHandover.project_id == project_id)
            .options(selectinload(ContractorHandover.credits))
            .order_by(ContractorHandover.happened_at.desc(), ContractorHandover.id.desc())
        )
    )
    ids = {h.from_contractor_id for h in handovers} | {
        h.to_contractor_id for h in handovers if h.to_contractor_id
    }
    names = {
        c.id: c.name for c in db.scalars(select(Contractor).where(Contractor.id.in_(ids)))
    } if ids else {}

    return [
        HandoverRead(
            id=h.id,
            scope=AssignmentScope(h.scope),
            scope_label=h.scope_label,
            from_contractor_id=h.from_contractor_id,
            from_contractor_name=names.get(h.from_contractor_id),
            to_contractor_id=h.to_contractor_id,
            to_contractor_name=names.get(h.to_contractor_id) if h.to_contractor_id else None,
            frozen_paise=sum(c.earned_paise for c in h.credits),
            item_count=len(h.credits),
            note=h.note,
            created_by_label=h.created_by_label,
            happened_at=h.happened_at,
            credits=[
                HandoverCreditRead(
                    item_kind=ItemKind(c.item_kind),
                    item_id=c.item_id,
                    item_label=c.item_label,
                    earned_paise=c.earned_paise,
                    progress_pct=c.progress_pct,
                )
                for c in h.credits
            ],
        )
        for h in handovers
    ]


# --- writes ----------------------------------------------------------------


def _validate(db: Session, assignments: list[AssignmentInput]) -> None:
    ids = {a.contractor_id for a in assignments if a.contractor_id is not None}
    if ids:
        found = set(db.scalars(select(Contractor.id).where(Contractor.id.in_(ids))))
        if found != ids:
            raise NotFoundError("Contractor not found.")

    seen: set[tuple[str, int | None]] = set()
    for assignment in assignments:
        if assignment.scope is AssignmentScope.FLOOR and assignment.floor_id is None:
            raise DomainError("A floor assignment needs a floor.")
        if assignment.scope is AssignmentScope.FLAT and assignment.flat_id is None:
            raise DomainError("A flat assignment needs a flat.")
        key = (
            assignment.scope.value,
            assignment.floor_id if assignment.scope is AssignmentScope.FLOOR
            else assignment.flat_id,
        )
        if key in seen:
            raise DomainError("The same floor or flat was assigned twice in one request.")
        seen.add(key)


def preview(db: Session, project_id: int, assignments: list[AssignmentInput]) -> int:
    """What would be frozen if these assignments were applied, in paise.

    Lets the UI put a number in front of the user before they commit to a
    handover, without writing anything. Read-only: no commit.
    """
    _validate(db, assignments)
    project = _structure(db, project_id)
    total = 0
    for assignment in assignments:
        target = _resolve(project, assignment)
        for _, _, _, _, increment, _ in _pending_credits(db, project, target, assignment):
            total += increment
    return total


def _pending_credits(
    db: Session, project: Project, target: _Target, assignment: AssignmentInput
):
    """Yield the credits a change to `target` would freeze, without writing.

    One entry per item whose holder actually changes and who has unfrozen
    earnings on it: (flat, item, kind, outgoing_contractor_id, increment,
    progress_pct).
    """
    # Imported inside the function, not at module scope: payout_service imports
    # this module for the structural reads above, and only this write path
    # needs to price anything. Pricing goes through payout_service.Pricer so
    # the frozen figure is exactly what the payment page was showing.
    from app.services import payout_service

    pricer = payout_service.Pricer(rate_service.rate_book(db, project.id))
    credited = payout_service.credits_by_item(db, project.id)

    for flat in target.flats:
        floor = _floor_of(project, flat)
        before = _holder_of_flat(project, floor, flat)
        after = _holder_after(project, floor, flat, target, assignment)
        if before is None or before == after:
            continue
        for item, kind in (
            *((d, ItemKind.DOOR) for d in flat.doors),
            *((f, ItemKind.FRAME) for f in flat.frames),
        ):
            ctx = payout_service.ItemContext(
                item=item,
                kind=kind,
                floor_number=floor.floor_number,
                flat_number=flat.flat_number,
                contractor_id=before,
            )
            increment = handover_increment(
                pricer.earned(ctx), credited.get((kind.value, item.id), 0)
            )
            if increment > 0:
                yield flat, item, kind, before, increment, progress_pct(item, kind)


def _holder_after(
    project: Project, floor: Floor, flat: Flat, target: _Target, assignment: AssignmentInput
) -> int | None:
    """Who would hold `flat` once this one assignment is applied."""
    project_id = project.contractor_id
    floor_id = floor.contractor_id
    flat_id = flat.contractor_id
    if target.scope is AssignmentScope.PROJECT:
        project_id = assignment.contractor_id
    elif target.scope is AssignmentScope.FLOOR:
        floor_id = assignment.contractor_id
    else:
        flat_id = assignment.contractor_id
    return holder_of(flat_id, floor_id, project_id)


def reconcile(
    db: Session,
    project_id: int,
    assignments: list[AssignmentInput],
    *,
    actor: User | None = None,
    capture_handover: bool = True,
    note: str | None = None,
) -> ProjectAssignmentsRead:
    """Apply a batch of assignments, freezing outgoing earnings as it goes.

    `capture_handover=False` is the escape hatch for fixing a mis-typed
    assignment moments after making it, where no work has changed hands and a
    frozen credit would be a lie. It is never the default: forgetting to
    capture silently transfers one contractor's money to another.
    """
    _validate(db, assignments)
    project = _structure(db, project_id)

    for assignment in assignments:
        target = _resolve(project, assignment)
        if capture_handover:
            _freeze(db, project, target, assignment, actor=actor, note=note)
        target.row.contractor_id = assignment.contractor_id

    db.commit()
    return read_assignments(db, project_id)


def _freeze(
    db: Session,
    project: Project,
    target: _Target,
    assignment: AssignmentInput,
    *,
    actor: User | None,
    note: str | None,
) -> None:
    """Record one handover per outgoing contractor affected by this change.

    A single change can move work away from more than one contractor at once —
    unassigning a floor override drops its flats back to whoever the project
    default is, and a flat inside it may have had its own — so credits are
    grouped by who is losing the work, not by the assignment.
    """
    pending = list(_pending_credits(db, project, target, assignment))
    if not pending:
        return

    by_contractor: dict[int, list] = {}
    for entry in pending:
        by_contractor.setdefault(entry[3], []).append(entry)

    for from_contractor_id, entries in by_contractor.items():
        handover = ContractorHandover(
            project_id=project.id,
            from_contractor_id=from_contractor_id,
            to_contractor_id=assignment.contractor_id,
            scope=target.scope.value,
            floor_id=target.row.id if target.scope is AssignmentScope.FLOOR else None,
            flat_id=target.row.id if target.scope is AssignmentScope.FLAT else None,
            scope_label=target.label,
            note=note,
            created_by_id=actor.id if actor else None,
            created_by_label=(actor.full_name or actor.username) if actor else None,
        )
        db.add(handover)
        for flat, item, kind, _, increment, pct in entries:
            handover.credits.append(
                ItemEarningCredit(
                    project_id=project.id,
                    contractor_id=from_contractor_id,
                    item_kind=kind.value,
                    item_id=item.id,
                    item_label=_item_label(_floor_of(project, flat), flat, item, kind),
                    earned_paise=increment,
                    progress_pct=pct,
                )
            )


def blocking_reasons(db: Session, contractor_id: int) -> list[str]:
    """Why this contractor can't be deleted yet, in plain words.

    Anything that would orphan a payout: a live assignment at any level, money
    frozen from a past handover, a recorded payment, or a rate card negotiated
    for them.
    """
    reasons = []
    assigned = db.scalar(
        select(Project.id)
        .outerjoin(Floor, Floor.project_id == Project.id)
        .outerjoin(Flat, Flat.floor_id == Floor.id)
        .where(
            or_(
                Project.contractor_id == contractor_id,
                Floor.contractor_id == contractor_id,
                Flat.contractor_id == contractor_id,
            )
        )
        .limit(1)
    )
    if assigned is not None:
        reasons.append("still assigned to work on one or more projects")
    if db.scalar(
        select(ItemEarningCredit.id)
        .where(ItemEarningCredit.contractor_id == contractor_id)
        .limit(1)
    ) is not None:
        reasons.append("has earnings frozen from a handover")
    if db.scalar(
        select(ContractorPayment.id)
        .where(ContractorPayment.contractor_id == contractor_id)
        .limit(1)
    ) is not None:
        reasons.append("has recorded payments")
    if db.scalar(
        select(ProjectRate.id).where(ProjectRate.contractor_id == contractor_id).limit(1)
    ) is not None:
        reasons.append("has negotiated rates on a project")
    return reasons


def read_assignment_of(db: Session, project_id: int, contractor_id: int) -> AssignmentRead:
    project = _structure(db, project_id)
    return AssignmentRead(
        contractor_id=contractor_id,
        scope_label=scope_label(db, project, contractor_id),
        parts=_scope_parts(project, contractor_id),
    )
