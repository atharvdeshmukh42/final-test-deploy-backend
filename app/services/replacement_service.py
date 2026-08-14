"""A door/frame owed a replacement — damaged, wrong size, or fitted at the
wrong opening.

Every incident collapses to the same shape: one item ("the source") is
missing its unit and gets `replacement_pending=True`; the record tracks that
through review to a close. The wrong-opening reasons additionally involve a
second item ("the receiver") — the opening the door actually ended up in —
which is resolved and normalised here so the record always reads the same
way regardless of which of the two openings it was reported from.

Money is never touched: a re-fit is not paid, so nothing here ever calls
item_service.update_installation or flips a checklist field. Only the stage
changes (see domain.installation.item_stage); the checklist is untouched
until the fitter ticks it themselves through the normal dialog, same as any
other install step.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, DomainError, NotFoundError
from app.domain.enums import (
    CostBearer,
    EventType,
    ItemKind,
    ItemStatus,
    Phase,
    ReplacementFix,
    ReplacementReason,
    ReplacementState,
)
from app.models import Flat, Floor, ItemReplacement, User
from app.schemas.replacement import AddItemOnSiteCreate, ReplacementCreate, ReplacementReview
from app.services import event_service
from app.services.item_service import DOOR, FRAME, KindSpec

_KIND_SPEC: dict[ItemKind, KindSpec] = {DOOR.kind: DOOR, FRAME.kind: FRAME}

# The two directions of the same wrong-opening event. FITTED_ELSEWHERE is
# reported from the opening whose door went missing; FITTED_FROM_ELSEWHERE is
# reported from the opening that door turned up in. Either way the record
# ends up describing the same pair of openings the same way (see report()).
_ELSEWHERE_REASONS = (ReplacementReason.FITTED_ELSEWHERE, ReplacementReason.FITTED_FROM_ELSEWHERE)

# Fixes that need no further physical step once the office chooses them —
# there is nothing to send from a factory or wait on, so the record closes
# immediately at approval instead of sitting open in the queue.
_CLOSES_ON_APPROVAL = (ReplacementFix.USE_SPARE, ReplacementFix.WRITE_OFF)


@dataclass(frozen=True)
class _Located:
    project_id: int
    label: str | None


def _load_item(db: Session, kind: ItemKind, item_id: int) -> Any:
    spec = _KIND_SPEC[kind]
    item = db.get(spec.model, item_id)
    if item is None:
        raise NotFoundError(f"{spec.label} not found.")
    return item


def _locate(db: Session, item: Any) -> _Located:
    if item.flat_id is None:
        raise DomainError("This item is not attached to a project.")
    row = db.execute(
        select(Floor.project_id, Flat.flat_number)
        .join(Flat, Flat.floor_id == Floor.id)
        .where(Flat.id == item.flat_id)
    ).first()
    if row is None:
        raise DomainError("This item is not attached to a project.")
    project_id, flat_number = row
    type_code = getattr(item, "door_type", None) or getattr(item, "frame_type", None)
    parts = [p for p in (type_code, f"Flat {flat_number}" if flat_number else None) if p]
    return _Located(project_id=project_id, label=" · ".join(parts) or None)


def _load_row(db: Session, project_id: int, replacement_id: int) -> ItemReplacement:
    row = db.scalars(
        select(ItemReplacement).where(
            ItemReplacement.id == replacement_id, ItemReplacement.project_id == project_id
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Replacement not found.")
    return row


def project_id_of_item(db: Session, kind: ItemKind, item_id: int) -> int:
    """Resolve a door/frame's project id, for the per-project access check
    before `report` runs — mirrors production_service.project_id_of_flat."""
    return _locate(db, _load_item(db, kind, item_id)).project_id


def list_for_project(db: Session, project_id: int) -> list[ItemReplacement]:
    return list(
        db.scalars(
            select(ItemReplacement)
            .where(ItemReplacement.project_id == project_id)
            .order_by(ItemReplacement.created_at.desc())
        ).all()
    )


def _measurement_fields(kind: ItemKind) -> tuple[str, ...]:
    return ("wall_width", "height", "width") if kind is ItemKind.FRAME else ("height", "width")


def _receive_unit(receiver: Any, kind: ItemKind, source: Any) -> None:
    """The receiving opening inherits whatever it's missing from the door/frame
    actually sitting in it — its own recorded values (if any) are always kept.
    Advances it out of Measurement so its checklist opens; nothing else about
    its phase/status is disturbed if it's already further along."""
    for field in _measurement_fields(kind):
        if getattr(receiver, field, None) is None:
            setattr(receiver, field, getattr(source, field, None))
    if receiver.dispatched_on is None:
        receiver.dispatched_on = source.dispatched_on or date.today()
    if receiver.phase == Phase.MEASUREMENT.value:
        receiver.phase = Phase.INSTALLATION.value
        receiver.status = ItemStatus.PENDING.value


def report(
    db: Session,
    project_id: int,
    kind: ItemKind,
    item_id: int,
    payload: ReplacementCreate,
    actor: User,
) -> ItemReplacement:
    item = _load_item(db, kind, item_id)
    where = _locate(db, item)
    if where.project_id != project_id:
        raise NotFoundError(f"{_KIND_SPEC[kind].label} not found.")
    if getattr(item, "replacement_pending", False):
        raise ConflictError("This opening already has an open replacement report.")

    source, source_where, source_kind = item, where, kind
    receiver, receiver_where, target_kind = None, None, None

    if payload.reason in _ELSEWHERE_REASONS:
        if payload.target_item_kind is None or payload.target_item_id is None:
            raise DomainError("Pick the other opening involved.")
        if payload.target_item_kind != kind:
            raise DomainError(
                "A door can only be linked to another door, a frame to another frame."
            )
        target = _load_item(db, payload.target_item_kind, payload.target_item_id)
        target_where = _locate(db, target)
        if target_where.project_id != project_id:
            raise DomainError("The other opening must be in the same project.")
        target_kind = payload.target_item_kind

        if payload.reason is ReplacementReason.FITTED_ELSEWHERE:
            # This opening's door went to `target` — target is the receiver.
            # `item` (== source) must itself be past Measurement: something
            # was fitted here for it to now be missing.
            receiver, receiver_where = target, target_where
        else:
            # A door from `target` ended up here — this item is the receiver,
            # so the roles flip: `target` is the one now missing its unit.
            # `item` (== receiver) may still be sitting in Measurement — that
            # is exactly the case _receive_unit exists to advance out of.
            source, source_where, source_kind = target, target_where, target_kind
            receiver, receiver_where = item, where
            if getattr(source, "replacement_pending", False):
                raise ConflictError("That opening already has an open replacement report.")

        if receiver.status in (ItemStatus.INSTALLED.value, ItemStatus.CHECKED_DONE.value):
            raise ConflictError(
                f"{receiver_where.label or 'That opening'} is already installed — "
                "check the flat and type before continuing."
            )
        _receive_unit(receiver, target_kind, source)

    # Checked against the resolved source, not the originally-reported item:
    # for FITTED_FROM_ELSEWHERE, `item` is the receiver and may legitimately
    # still be in Measurement — only `source` must be past it.
    if source.phase == Phase.MEASUREMENT.value:
        raise DomainError("Nothing has been fitted here yet — there is nothing to replace.")

    source.replacement_pending = True

    row = ItemReplacement(
        project_id=project_id,
        item_kind=source_kind.value,
        item_id=source.id,
        item_label=source_where.label,
        reason=payload.reason.value,
        qty=payload.qty,
        target_item_kind=target_kind.value if target_kind else None,
        target_item_id=receiver.id if receiver is not None else None,
        target_item_label=receiver_where.label if receiver_where else None,
        note=payload.note,
        reported_by_id=actor.id,
        reported_by_label=actor.full_name or actor.username,
    )
    db.add(row)

    event_service.record(
        db, project_id=project_id, item_kind=source_kind, item_id=source.id,
        event_type=EventType.REPLACEMENT_REPORTED, item_label=source_where.label,
        detail=(
            f"{payload.reason.value.replace('_', ' ').capitalize()}"
            + (f" — fitted at {receiver_where.label}" if receiver_where else "")
        ),
        actor=actor,
    )
    if receiver is not None and target_kind is not None:
        event_service.record(
            db, project_id=project_id, item_kind=target_kind, item_id=receiver.id,
            event_type=EventType.UNIT_RECEIVED, item_label=receiver_where.label,
            detail=f"Received the unit meant for {source_where.label}", actor=actor,
        )

    db.commit()
    db.refresh(row)
    return row


def set_photo(
    db: Session, project_id: int, replacement_id: int, photo_path: str
) -> ItemReplacement:
    row = _load_row(db, project_id, replacement_id)
    row.photo_path = photo_path
    db.commit()
    db.refresh(row)
    return row


def review(
    db: Session, project_id: int, replacement_id: int, payload: ReplacementReview, actor: User
) -> ItemReplacement:
    row = _load_row(db, project_id, replacement_id)
    if row.state != ReplacementState.REPORTED.value:
        raise ConflictError("This replacement has already been reviewed.")

    row.reviewed_by_id = actor.id
    row.reviewed_by_label = actor.full_name or actor.username
    row.reviewed_at = datetime.now(UTC)
    row.review_note = payload.note

    if not payload.decision:
        row.state = ReplacementState.REJECTED.value
        _clear_pending(db, row)
        event_service.record(
            db, project_id=project_id, item_kind=ItemKind(row.item_kind), item_id=row.item_id,
            event_type=EventType.REPLACEMENT_REJECTED, item_label=row.item_label,
            detail=payload.note, actor=actor,
        )
        db.commit()
        db.refresh(row)
        return row

    if payload.fix is None:
        raise DomainError("Choose how this will be fixed.")
    row.fix = payload.fix.value
    row.cost_bearer = (payload.cost_bearer or CostBearer.UNKNOWN).value

    closes_now = payload.fix in _CLOSES_ON_APPROVAL
    row.state = ReplacementState.CLOSED.value if closes_now else ReplacementState.APPROVED.value
    if closes_now:
        row.closed_at = datetime.now(UTC)
        _clear_pending(db, row)

    event_service.record(
        db, project_id=project_id, item_kind=ItemKind(row.item_kind), item_id=row.item_id,
        event_type=EventType.REPLACEMENT_APPROVED, item_label=row.item_label,
        detail=f"{payload.fix.value.replace('_', ' ').capitalize()}", actor=actor,
    )
    if closes_now:
        event_service.record(
            db, project_id=project_id, item_kind=ItemKind(row.item_kind), item_id=row.item_id,
            event_type=EventType.REPLACEMENT_CLOSED, item_label=row.item_label, actor=actor,
        )
    db.commit()
    db.refresh(row)
    return row


def mark_sent(
    db: Session, project_id: int, replacement_id: int, resent_on: date | None, actor: User
) -> ItemReplacement:
    row = _load_row(db, project_id, replacement_id)
    if row.state != ReplacementState.APPROVED.value or row.fix != ReplacementFix.REMAKE.value:
        raise ConflictError("Only an approved remake can be marked sent.")
    row.state = ReplacementState.SENT.value
    row.resent_on = resent_on or date.today()
    event_service.record(
        db, project_id=project_id, item_kind=ItemKind(row.item_kind), item_id=row.item_id,
        event_type=EventType.REPLACEMENT_SENT, item_label=row.item_label,
        detail=f"{row.resent_on:%d %b %Y}", actor=actor,
    )
    db.commit()
    db.refresh(row)
    return row


def mark_closed(db: Session, project_id: int, replacement_id: int, actor: User) -> ItemReplacement:
    row = _load_row(db, project_id, replacement_id)
    if row.state not in (ReplacementState.APPROVED.value, ReplacementState.SENT.value):
        raise ConflictError("Only an approved replacement can be closed.")
    row.state = ReplacementState.CLOSED.value
    row.closed_at = datetime.now(UTC)
    _clear_pending(db, row)
    event_service.record(
        db, project_id=project_id, item_kind=ItemKind(row.item_kind), item_id=row.item_id,
        event_type=EventType.REPLACEMENT_CLOSED, item_label=row.item_label, actor=actor,
    )
    db.commit()
    db.refresh(row)
    return row


def _clear_pending(db: Session, row: ItemReplacement) -> None:
    item = db.get(_KIND_SPEC[ItemKind(row.item_kind)].model, row.item_id)
    if item is not None:
        item.replacement_pending = False


def open_count(db: Session, project_id: int) -> int:
    rows = list_for_project(db, project_id)
    return sum(1 for r in rows if ReplacementState(r.state).is_open)


def add_item_on_site(
    db: Session, project_id: int, flat_id: int, payload: AddItemOnSiteCreate, actor: User
) -> Any:
    flat = db.scalars(
        select(Flat).join(Floor, Flat.floor_id == Floor.id).where(
            Flat.id == flat_id, Floor.project_id == project_id
        )
    ).one_or_none()
    if flat is None:
        raise NotFoundError("Flat not found in this project.")

    spec = _KIND_SPEC[payload.kind]
    item = spec.model(
        flat_id=flat.id,
        unit=payload.unit,
        qty=1,
        phase=Phase.MEASUREMENT.value,
        status=ItemStatus.PENDING.value,
        added_on_site=True,
    )
    if payload.kind is ItemKind.DOOR:
        item.door_type = payload.type_code
        item.height = payload.height
        item.width = payload.width
    else:
        item.frame_type = payload.type_code
        item.height = payload.height
        item.width = payload.width
        item.wall_width = payload.wall_width

    db.add(item)
    db.flush()

    where = _locate(db, item)
    event_service.record(
        db, project_id=project_id, item_kind=payload.kind, item_id=item.id,
        event_type=EventType.ADDED_ON_SITE, item_label=where.label, actor=actor,
    )
    db.commit()
    db.refresh(item)
    return item
