"""Applies a dispatch sheet: marks existing items as dispatched/delivered.

Dispatch is idempotent — an item already carrying a dispatch date is left
untouched, so re-uploading the same sheet changes nothing. Rows that reference a
flat or type not present in the project are reported as warnings, never created:
dispatch only ever marks items that a building-plan / frame-report import created.
"""

import logging
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import EventType, ItemKind, ItemStatus
from app.domain.excel.long import LongResult
from app.models import Door, Flat, Floor, Frame, User
from app.schemas.common import ImportSummary, RowWarningOut
from app.services import event_service

logger = logging.getLogger(__name__)

_KIND = {
    ItemKind.DOOR: (Door, "door_type", "Door"),
    ItemKind.FRAME: (Frame, "frame_type", "Frame"),
}


def apply_dispatch(
    db: Session, *, project_id: int, kind: ItemKind, result: LongResult, actor: User | None = None
) -> ImportSummary:
    model, type_field, label = _KIND[kind]
    warnings = [RowWarningOut(row_index=w.row_index, reason=w.reason) for w in result.warnings]
    dispatched = 0
    already = 0
    today = date.today()

    # Flats in this project, keyed by (floor_number, flat_number), loaded once.
    flats = {
        (floor.floor_number, flat.flat_number): flat
        for floor, flat in db.execute(
            select(Floor, Flat).join(Flat, Flat.floor_id == Floor.id).where(
                Floor.project_id == project_id
            )
        ).all()
    }

    for row in result.rows:
        flat = flats.get((row.floor_number, row.flat_number))
        if flat is None:
            warnings.append(
                RowWarningOut(
                    row_index=row.row_index,
                    reason=f"Flat {row.flat_number} not in project.",
                )
            )
            continue

        item = db.scalars(
            select(model).where(
                model.flat_id == flat.id, getattr(model, type_field) == row.type_code
            )
        ).first()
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

        if item.dispatched_on is not None:
            already += 1
            continue

        item.dispatched_on = row.dispatched_on or today
        if item.status == ItemStatus.PENDING:
            item.status = ItemStatus.DELIVERED
        dispatched += 1
        label = " · ".join(p for p in (row.type_code, f"Flat {row.flat_number}") if p) or None
        event_service.record(
            db, project_id=project_id, item_kind=kind, item_id=item.id,
            event_type=EventType.DISPATCHED, item_label=label,
            detail=f"{item.dispatched_on:%d %b %Y}", actor=actor,
        )

    db.commit()

    if already:
        logger.info("dispatch %s: %d already dispatched, left untouched", kind.value, already)

    return ImportSummary(
        report=f"dispatch-{kind.value}",
        rows_processed=len(result.rows),
        rows_skipped=len(warnings),
        items_updated=dispatched,
        warnings=warnings,
    )
