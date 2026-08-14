"""Applies a parsed site sheet: measurements, a door's opening side / a frame's
style, installation checklist ticks, and issue flags recorded offline in the
field app.

Never creates items — a site sheet only ever updates doors/frames that a prior
building-plan/frame-plan import already created. Dimensions and classification
are written only while the item is in the Measurement phase, the same rule
`item_service.update_measurements` enforces on single edits; checklist booleans
are written only once the item has been dispatched. A column absent from a row
means "no value from the sheet" and is left untouched — never treated as a
clear, which is why this does not simply replay `update_measurements` (its
payload always carries every field, `None` included).

Checklist flags reuse `item_service.update_installation` per item: its
`exclude_none` payload already has the right partial-field semantics, and reuse
avoids re-deriving the status/event/milestone logic a second time.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError
from app.domain.enums import EventType, ItemKind, Phase
from app.domain.excel.site_sheet import SiteResult, SiteRow
from app.models import Door, Flat, Floor, Frame, User
from app.schemas.common import ImportSummary, RowWarningOut
from app.schemas.item import DoorInstallationUpdate, FrameInstallationUpdate
from app.services import event_service, item_service, tolerance_service

_KIND = {
    ItemKind.DOOR: (Door, "door_type", "Door", item_service.DOOR, DoorInstallationUpdate),
    ItemKind.FRAME: (Frame, "frame_type", "Frame", item_service.FRAME, FrameInstallationUpdate),
}


def _find_item(db: Session, project_id: int, model: type, type_field: str, row: SiteRow) -> Any:
    return db.scalars(
        select(model)
        .join(Flat, model.flat_id == Flat.id)
        .join(Floor, Flat.floor_id == Floor.id)
        .where(
            Floor.project_id == project_id,
            Flat.flat_number == row.flat_number,
            getattr(model, type_field) == row.type_code,
        )
    ).first()


def _door_tolerance(db: Session, project_id: int, item: Any) -> dict[str, float]:
    tol = tolerance_service.tolerances_map(db, project_id)
    height_tol, width_tol = tol.get(item.door_type or "", (None, None))
    return {"height": height_tol or 0.0, "width": width_tol or 0.0}


def _apply_dimensions(item: Any, kind: ItemKind, dimensions: dict[str, float], tol: dict) -> bool:
    """Write only the fields present in `dimensions`. Doors deduct the project's
    standard tolerance and record it, mirroring `item_service._set_dimension`."""
    changed = False
    for field_name, value in dimensions.items():
        if kind is ItemKind.DOOR and field_name in ("height", "width"):
            new = round(value - tol[field_name], 3)
            if getattr(item, field_name) != new:
                setattr(item, field_name, new)
                setattr(item, f"{field_name}_tolerance", tol[field_name])
                changed = True
        elif getattr(item, field_name, None) != value:
            setattr(item, field_name, value)
            changed = True
    return changed


def _apply_classification(item: Any, classification: dict[str, str]) -> bool:
    """Write the kind's classification field (a door's opening side, a frame's
    style) when the sheet carried one. Only ever a set, never a clear — an
    empty dict means the field app had nothing to say about it."""
    changed = False
    for field_name, value in classification.items():
        if getattr(item, field_name, None) != value:
            setattr(item, field_name, value)
            changed = True
    return changed


def _dimension_label(row: SiteRow) -> str:
    return f"{row.type_code} · Flat {row.flat_number}"


def apply_site_sheet(
    db: Session, *, project_id: int, kind: ItemKind, result: SiteResult, actor: User | None = None
) -> ImportSummary:
    model, type_field, label, spec, installation_schema = _KIND[kind]
    warnings = [RowWarningOut(row_index=w.row_index, reason=w.reason) for w in result.warnings]
    items_updated = 0

    for row in result.rows:
        item = _find_item(db, project_id, model, type_field, row)
        if item is None:
            warnings.append(
                RowWarningOut(
                    row_index=row.row_index,
                    reason=(
                        f"No {label.lower()} of type {row.type_code!r} "
                        f"in flat {row.flat_number}."
                    ),
                )
            )
            continue

        row_changed = False

        if row.dimensions or row.classification:
            if item.phase != Phase.MEASUREMENT:
                warnings.append(
                    RowWarningOut(
                        row_index=row.row_index,
                        reason=(
                            f"{row.type_code} in flat {row.flat_number} is past the "
                            "Measurement phase; measurements were left unchanged."
                        ),
                    )
                )
            else:
                tol = (
                    _door_tolerance(db, project_id, item)
                    if kind is ItemKind.DOOR
                    else {}
                )
                dims_changed = _apply_dimensions(item, kind, row.dimensions, tol)
                class_changed = _apply_classification(item, row.classification)
                if dims_changed or class_changed:
                    row_changed = True
                    event_service.record(
                        db, project_id=project_id, item_kind=kind, item_id=item.id,
                        event_type=EventType.MEASURED, item_label=_dimension_label(row),
                        detail=f"{item.width:g} × {item.height:g} {item.unit or 'mm'}"
                        if item.width and item.height else None,
                        actor=actor,
                    )

        if row.checklist:
            try:
                item_service.update_installation(
                    db, spec, item.id, installation_schema(**row.checklist), actor=actor
                )
                row_changed = True
            except ConflictError as exc:
                # `update_installation` refuses for several distinct reasons —
                # not dispatched, a replacement is open, or (polish doors) the
                # three coats aren't done before handover. Report the one that
                # actually fired rather than assuming the first.
                warnings.append(
                    RowWarningOut(
                        row_index=row.row_index,
                        reason=(
                            f"{row.type_code} in flat {row.flat_number}: {exc} "
                            "Checklist flags were left unchanged."
                        ),
                    )
                )

        if result.has_builder_flag_column and row.flag_reason_builder != (
            item.pending_reasons_builder or None
        ):
            item_service.update_pending_reasons(
                db, spec, item.id, row.flag_reason_builder, category="builder", actor=actor
            )
            row_changed = True

        if result.has_carpenter_flag_column and row.flag_reason_carpenter != (
            item.pending_reasons_carpenter or None
        ):
            item_service.update_pending_reasons(
                db, spec, item.id, row.flag_reason_carpenter, category="carpenter", actor=actor
            )
            row_changed = True

        if row_changed:
            items_updated += 1

    db.commit()

    return ImportSummary(
        report=f"site-sheet-{kind.value}",
        rows_processed=len(result.rows),
        rows_skipped=len(warnings),
        items_updated=items_updated,
        warnings=warnings,
    )
