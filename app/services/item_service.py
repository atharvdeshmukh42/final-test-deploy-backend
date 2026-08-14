"""Measurement, pending-reason and installation updates for doors and frames.

One implementation parameterised by item kind. The prototype had two
near-identical copies of each operation that were free to drift apart.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, DomainError, InvalidPhaseError, NotFoundError
from app.domain.enums import EventType, ItemKind, ItemStatus, Phase
from app.domain.installation import (
    HANDOVER_FIELD,
    POLISH_SUBTASKS,
    SUBTASKS_BY_KIND,
    derive_status,
    is_delivered,
    is_replacement_pending,
    polish_handover_blocked,
)
from app.models import Door, Flat, Floor, Frame, User
from app.services import event_service, rate_service, tolerance_service


@dataclass(frozen=True)
class KindSpec:
    kind: ItemKind
    model: type
    label: str


DOOR = KindSpec(ItemKind.DOOR, Door, "Door")
FRAME = KindSpec(ItemKind.FRAME, Frame, "Frame")

# field -> human label, per kind, for history detail (e.g. "Lock Fitting").
_SUBTASK_LABELS: dict[ItemKind, dict[str, str]] = {
    kind: {t.field: t.label for t in tasks} for kind, tasks in SUBTASKS_BY_KIND.items()
}
# Polish coats are door-only and conditional (only tracked when the door's
# type has polish enabled), so they live outside SUBTASKS_BY_KIND but still
# need history labels.
_SUBTASK_LABELS[ItemKind.DOOR].update({t.field: t.label for t in POLISH_SUBTASKS})


def _load(db: Session, spec: KindSpec, item_id: int) -> Any:
    item = db.get(spec.model, item_id)
    if item is None:
        raise NotFoundError(f"{spec.label} not found.")
    return item


def _project_id_of(db: Session, item: Any) -> int | None:
    if item.flat_id is None:
        return None
    return db.scalar(
        select(Floor.project_id)
        .join(Flat, Flat.floor_id == Floor.id)
        .where(Flat.id == item.flat_id)
    )


def _locate(db: Session, item: Any) -> tuple[int | None, str | None]:
    """The item's project id and a short display label ("D2 · Flat 401") for
    history, in one query."""
    if item.flat_id is None:
        return None, None
    row = db.execute(
        select(Floor.project_id, Flat.flat_number)
        .join(Flat, Flat.floor_id == Floor.id)
        .where(Flat.id == item.flat_id)
    ).first()
    if row is None:
        return None, None
    project_id, flat_number = row
    type_code = getattr(item, "door_type", None) or getattr(item, "frame_type", None)
    parts = [p for p in (type_code, f"Flat {flat_number}" if flat_number else None) if p]
    return project_id, " · ".join(parts) or None


def update_measurements(
    db: Session, spec: KindSpec, item_id: int, payload: Any, *, actor: User | None = None
) -> Any:
    item = _load(db, spec, item_id)
    if item.phase != Phase.MEASUREMENT:
        raise InvalidPhaseError(
            f"Measurements can only be updated while the {spec.label.lower()} "
            "is in the Measurement phase."
        )

    # Only fields the client actually sent are touched — a field left out of the
    # request (e.g. the surveyor only re-entered width) must not wipe a
    # previously recorded value, which `exclude_unset=False` used to do by
    # filling every omitted field in with its schema default of None.
    data = payload.model_dump(exclude_unset=True)
    if spec.kind is ItemKind.DOOR:
        _apply_door_measurements(db, item, data)
    else:
        for field, value in data.items():
            setattr(item, field, value)
    _require_measurements(spec.kind, item)

    project_id, label = _locate(db, item)
    if project_id is not None:
        detail = _dimension_detail(item)
        event_service.record(
            db, project_id=project_id, item_kind=spec.kind, item_id=item.id,
            event_type=EventType.MEASURED, item_label=label, detail=detail, actor=actor,
        )
    db.commit()
    db.refresh(item)
    return item


def _dimension_detail(item: Any) -> str | None:
    if item.width and item.height:
        return f"{item.width:g} × {item.height:g} {item.unit or 'mm'}"
    return None


def _require_measurements(kind: ItemKind, item: Any) -> None:
    """Enforced on every save, not just the fields touched this time: a door's
    height/width and a frame's wall width must never end up null, whether that
    was this request's doing or a gap left by an earlier one."""
    if kind is ItemKind.DOOR:
        if item.height is None or item.width is None:
            raise DomainError("Door height and width are both required.")
    elif item.wall_width is None:
        raise DomainError("Frame wall width is required.")


def _apply_door_measurements(db: Session, item: Any, data: dict) -> None:
    """Store the raw height/width *after* deducting the project's standard tolerance
    for this door's type. The deducted tolerance is recorded on the item so the raw
    value can be reconstructed (raw = stored + tolerance) when the door is re-edited."""
    if "unit" in data and data["unit"] is not None:
        item.unit = data["unit"]
    if "opening_side" in data:
        item.opening_side = data["opening_side"]

    project_id = _project_id_of(db, item)
    tol = tolerance_service.tolerances_map(db, project_id) if project_id is not None else {}
    height_tol, width_tol = tol.get(item.door_type or "", (None, None))

    _set_dimension(item, data, "height", "height_tolerance", height_tol or 0.0)
    _set_dimension(item, data, "width", "width_tolerance", width_tol or 0.0)


def _set_dimension(item: Any, data: dict, field: str, tol_field: str, tol: float) -> None:
    if field not in data:
        return
    raw = data[field]
    if raw is None:
        setattr(item, field, None)
        setattr(item, tol_field, None)
        return
    setattr(item, field, round(float(raw) - tol, 3))
    setattr(item, tol_field, tol)


FlagCategory = Literal["builder", "carpenter"]

# category -> ("who flagged which reasons/timestamp field").
_FLAG_LABEL: dict[FlagCategory, str] = {"builder": "Builder", "carpenter": "Carpenter"}


def update_pending_reasons(
    db: Session,
    spec: KindSpec,
    item_id: int,
    reasons: str | None,
    *,
    category: FlagCategory = "builder",
    actor: User | None = None,
) -> Any:
    item = _load(db, spec, item_id)
    reasons_field = f"pending_reasons_{category}"
    timestamp_field = f"pending_timestamp_{category}"
    had_flag = bool(getattr(item, reasons_field))
    setattr(item, reasons_field, reasons or None)
    setattr(item, timestamp_field, datetime.now(UTC) if reasons else None)

    project_id, label = _locate(db, item)
    if project_id is not None and (reasons or had_flag):
        event = EventType.FLAGGED if reasons else EventType.FLAG_CLEARED
        event_service.record(
            db, project_id=project_id, item_kind=spec.kind, item_id=item.id,
            event_type=event, item_label=label,
            detail=f"{_FLAG_LABEL[category]}: {reasons}" if reasons else _FLAG_LABEL[category],
            actor=actor,
        )
    db.commit()
    db.refresh(item)
    return item


def update_installation(
    db: Session, spec: KindSpec, item_id: int, payload: Any, *, actor: User | None = None
) -> Any:
    item = _load(db, spec, item_id)
    if not is_delivered(item):
        raise ConflictError(
            f"This {spec.label.lower()} has not been dispatched yet, so it cannot be installed."
        )

    changes = payload.model_dump(exclude_none=True)

    if (changes.get(HANDOVER_FIELD) or changes.get("balance_6m")) and is_replacement_pending(item):
        raise ConflictError(
            f"This {spec.label.lower()} is waiting on a replacement — "
            "handover and retention are blocked until it's resolved."
        )
    if spec.kind is ItemKind.DOOR and changes.get("checking_handover") and not item.checking_handover:
        _guard_polish_before_handover(db, item, changes)

    before = {field: bool(getattr(item, field)) for field in changes}
    prev_status = item.status
    for field, value in changes.items():
        setattr(item, field, value)

    item.status = derive_status(item, spec.kind, current=item.status)
    _record_installation(db, spec, item, before, changes, prev_status, actor)
    db.commit()
    db.refresh(item)
    return item


def _guard_polish_before_handover(db: Session, item: Any, changes: dict[str, Any]) -> None:
    """Block marking a door as handed over while its rate-card type has polish
    enabled and not all three coats will be done after this update. Doors
    without polish (or without a project) are unaffected."""
    project_id = _project_id_of(db, item)
    if project_id is None:
        return
    if not rate_service.door_has_polish(db, project_id, item.door_type or ""):
        return
    prospective = {
        t.field: changes.get(t.field, bool(getattr(item, t.field, False))) for t in POLISH_SUBTASKS
    }
    if polish_handover_blocked(prospective):
        raise ConflictError(
            "Complete Filler coat, Second coat and Final coat before handover."
        )


def _record_installation(
    db: Session,
    spec: KindSpec,
    item: Any,
    before: dict[str, bool],
    changes: dict[str, Any],
    prev_status: str | None,
    actor: User | None,
) -> None:
    """One history row per sub-task that actually flipped, plus a milestone row
    when the item newly reaches Installed / Checked & Done."""
    project_id, label = _locate(db, item)
    if project_id is None:
        return
    labels = _SUBTASK_LABELS[spec.kind]
    for field, value in changes.items():
        if bool(value) == before[field]:
            continue  # unchanged; no noise
        event = EventType.SUBTASK_DONE if value else EventType.SUBTASK_UNDONE
        event_service.record(
            db, project_id=project_id, item_kind=spec.kind, item_id=item.id,
            event_type=event, item_label=label, detail=labels.get(field, field), actor=actor,
        )

    milestone = {
        ItemStatus.INSTALLED: EventType.INSTALLED,
        ItemStatus.CHECKED_DONE: EventType.CHECKED_DONE,
    }.get(item.status)
    if milestone is not None and item.status != prev_status:
        event_service.record(
            db, project_id=project_id, item_kind=spec.kind, item_id=item.id,
            event_type=milestone, item_label=label, actor=actor,
        )
