"""Applies a parsed report to the database.

One transaction for the whole file (the prototype committed per row, leaving
partial state behind on a mid-file failure) and idempotent (the prototype
blindly inserted, so re-importing a file doubled every door).
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import Phase
from app.domain.excel.parser import ParsedItem, ParseResult
from app.domain.excel.spec import ImportMode
from app.models import Door, Flat, Floor, Frame
from app.schemas.common import ImportSummary, RowWarningOut

logger = logging.getLogger(__name__)

_DIMENSION_FIELDS = ("height", "width", "wall_width")


def _get_or_create_floor(db: Session, project_id: int, number: str, counter: dict) -> Floor:
    floor = db.scalars(
        select(Floor).where(Floor.project_id == project_id, Floor.floor_number == number)
    ).first()
    if floor is None:
        floor = Floor(project_id=project_id, floor_number=number)
        db.add(floor)
        db.flush()
        counter["floors_created"] += 1
    return floor


def _get_or_create_flat(db: Session, floor: Floor, number: str, counter: dict) -> Flat:
    flat = db.scalars(
        select(Flat).where(Flat.floor_id == floor.id, Flat.flat_number == number)
    ).first()
    if flat is None:
        flat = Flat(floor_id=floor.id, flat_number=number)
        db.add(flat)
        db.flush()
        counter["flats_created"] += 1
    return flat


def _apply_values(target: object, item: ParsedItem) -> bool:
    changed = False
    for name, value in item.values.items():
        if name in _DIMENSION_FIELDS:
            new = float(value)
        elif name == "qty":
            new = int(value)
        else:
            continue
        if getattr(target, name, None) != new:
            setattr(target, name, new)
            changed = True
    return changed


def apply(
    db: Session, *, project_id: int, mode: ImportMode, result: ParseResult
) -> ImportSummary:
    counter = {"floors_created": 0, "flats_created": 0, "items_created": 0, "items_updated": 0}
    warnings = [RowWarningOut(row_index=w.row_index, reason=w.reason) for w in result.warnings]

    model = Frame if mode is ImportMode.CREATE_FRAMES else Door
    type_field = "frame_type" if model is Frame else "door_type"

    for row in result.rows:
        floor = _get_or_create_floor(db, project_id, row.floor_number, counter)
        flat = _get_or_create_flat(db, floor, row.flat_number, counter)

        existing = {
            getattr(obj, type_field): obj
            for obj in db.scalars(select(model).where(model.flat_id == flat.id)).all()
        }

        for item in row.items:
            record = existing.get(item.type_code)

            if record is None:
                record = model(flat_id=flat.id, **{type_field: item.type_code})
                _apply_values(record, item)
                db.add(record)
                existing[item.type_code] = record
                counter["items_created"] += 1
            elif record.phase != Phase.MEASUREMENT:
                # Already advanced past measurement — dimensions are locked, the
                # same rule item_service.update_measurements enforces on single edits.
                warnings.append(
                    RowWarningOut(
                        row_index=row.row_index,
                        reason=(
                            f"{item.type_code} in flat {row.flat_number} is past the "
                            "Measurement phase; dimensions were left unchanged."
                        ),
                    )
                )
            elif _apply_values(record, item):
                counter["items_updated"] += 1

    db.commit()

    return ImportSummary(
        report=result.spec_name,
        rows_processed=len(result.rows),
        rows_skipped=result.rows_skipped,
        warnings=warnings,
        **counter,
    )
