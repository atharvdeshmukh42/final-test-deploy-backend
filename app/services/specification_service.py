"""Project door/frame order specification: digitizes the paper order forms.

Doors and frames are both freely add-able lists — a project can have any
number of each, each identified by a user-chosen label (e.g. "Main Door",
"Bed Door 2"). Saving the card replaces each list wholesale: rows present in
the payload (by id) are updated, rows missing are deleted, rows with no id
are inserted — the same "whole list saves together" contract the door/frame
editors already use on the frontend.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ProjectDoorSpec, ProjectFrameSpec
from app.schemas.specification import (
    DoorSpecInput,
    DoorSpecRead,
    FrameSpecInput,
    FrameSpecRead,
    SpecificationCardRead,
)


def _door_spec_read(row: ProjectDoorSpec) -> DoorSpecRead:
    return DoorSpecRead(
        id=row.id,
        label=row.label,
        thickness=row.thickness,
        wood=row.wood,
        grade=row.grade,
        lipping=row.lipping,
        door_design=row.door_design,
        design_front=row.design_front,
        design_back=row.design_back,
        total_qty=row.total_qty,
        laminate_no_company=row.laminate_no_company,
        rate_paise=row.rate_paise,
        door_type=row.door_type,
    )


def _frame_spec_read(row: ProjectFrameSpec) -> FrameSpecRead:
    return FrameSpecRead(
        id=row.id,
        label=row.label,
        frame_type=row.frame_type,
        frame_style=row.frame_style,
        wall_thickness=row.wall_thickness,
        frame_thickness=row.frame_thickness,
        laminate_selection=row.laminate_selection,
        dati_check=row.dati_check,
        cover_molding=row.cover_molding,
        rubber_seal_gasket=row.rubber_seal_gasket,
        jamb_1_mm=row.jamb_1_mm,
        jamb_2_mm=row.jamb_2_mm,
        freight_by=row.freight_by,
        additional_specifications=row.additional_specifications,
    )


def read_card(db: Session, project_id: int) -> SpecificationCardRead:
    door_specs = db.scalars(
        select(ProjectDoorSpec)
        .where(ProjectDoorSpec.project_id == project_id)
        .order_by(ProjectDoorSpec.id)
    ).all()
    frame_specs = db.scalars(
        select(ProjectFrameSpec)
        .where(ProjectFrameSpec.project_id == project_id)
        .order_by(ProjectFrameSpec.id)
    ).all()
    return SpecificationCardRead(
        project_id=project_id,
        door_specs=[_door_spec_read(r) for r in door_specs],
        frame_specs=[_frame_spec_read(r) for r in frame_specs],
    )


def update_card(
    db: Session,
    project_id: int,
    door_specs: list[DoorSpecInput],
    frame_specs: list[FrameSpecInput],
) -> SpecificationCardRead:
    existing_doors = {
        r.id: r
        for r in db.scalars(
            select(ProjectDoorSpec).where(ProjectDoorSpec.project_id == project_id)
        )
    }
    kept_door_ids: set[int] = set()
    for update in door_specs:
        row = existing_doors.get(update.id) if update.id is not None else None
        if row is None:
            row = ProjectDoorSpec(project_id=project_id)
            db.add(row)
        else:
            kept_door_ids.add(row.id)
        row.label = update.label
        row.thickness = update.thickness
        row.wood = update.wood
        row.grade = update.grade
        row.lipping = update.lipping
        row.door_design = update.door_design
        row.design_front = update.design_front
        row.design_back = update.design_back
        row.total_qty = update.total_qty
        row.laminate_no_company = update.laminate_no_company
        row.rate_paise = update.rate_paise
        row.door_type = update.door_type
    for door_id, row in existing_doors.items():
        if door_id not in kept_door_ids:
            db.delete(row)

    existing_frames = {
        r.id: r
        for r in db.scalars(
            select(ProjectFrameSpec).where(ProjectFrameSpec.project_id == project_id)
        )
    }
    kept_frame_ids: set[int] = set()
    for update in frame_specs:
        row = existing_frames.get(update.id) if update.id is not None else None
        if row is None:
            row = ProjectFrameSpec(project_id=project_id)
            db.add(row)
        else:
            kept_frame_ids.add(row.id)
        row.label = update.label
        row.frame_type = update.frame_type
        row.frame_style = update.frame_style
        row.wall_thickness = update.wall_thickness
        row.frame_thickness = update.frame_thickness
        row.laminate_selection = update.laminate_selection
        row.dati_check = update.dati_check
        row.cover_molding = update.cover_molding
        row.rubber_seal_gasket = update.rubber_seal_gasket
        row.jamb_1_mm = update.jamb_1_mm
        row.jamb_2_mm = update.jamb_2_mm
        row.freight_by = update.freight_by
        row.additional_specifications = update.additional_specifications
    for frame_id, row in existing_frames.items():
        if frame_id not in kept_frame_ids:
            db.delete(row)

    db.commit()
    return read_card(db, project_id)
