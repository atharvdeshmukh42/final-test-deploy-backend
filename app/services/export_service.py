"""Builds a downloadable .xlsx for a project's building plan or frame report.

The output mirrors the planner's standard layout (see `export_layout`) so it can
be re-imported through the same header-driven parser. openpyxl is already a
dependency (used for reading); here it writes.
"""

import io

from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import NotFoundError
from app.domain.enums import ItemKind
from app.domain.excel.export_layout import (
    SITE_STANDARDS_TITLE,
    FlatExport,
    FrameStandardRow,
    SiteFlatExport,
    SiteItemExport,
    SiteStandardRow,
    build_frame_standard_grid,
    build_grid,
    build_long_grid,
    build_site_grid,
    build_site_standards_grid,
)
from app.domain.installation import site_sheet_subtasks
from app.models import Flat, Floor, Project
from app.services import rate_service, standard_frame_service, tolerance_service

_ATTRS: dict[ItemKind, tuple[str, ...]] = {
    ItemKind.DOOR: ("height", "width"),
    ItemKind.FRAME: ("wall_width", "height", "width"),
}
_TYPE_ATTR = {ItemKind.DOOR: "door_type", ItemKind.FRAME: "frame_type"}
_SHEET_TITLE = {ItemKind.DOOR: "Building Plan", ItemKind.FRAME: "Frame Report"}


def _load_project(db: Session, project_id: int, kind: ItemKind) -> Project | None:
    child = Flat.doors if kind is ItemKind.DOOR else Flat.frames
    return db.scalars(
        select(Project)
        .where(Project.id == project_id)
        .options(selectinload(Project.floors).selectinload(Floor.flats).selectinload(child))
    ).first()


def _collect_flats(project: Project, kind: ItemKind) -> list[FlatExport]:
    type_attr = _TYPE_ATTR[kind]
    attrs = _ATTRS[kind]
    flats: list[FlatExport] = []
    for floor in project.floors:
        for flat in floor.flats:
            items: dict[str, dict[str, float]] = {}
            source = flat.doors if kind is ItemKind.DOOR else flat.frames
            for item in source:
                code = getattr(item, type_attr)
                if not code:
                    continue
                items[code] = {a: getattr(item, a) for a in attrs if getattr(item, a) is not None}
            flats.append(
                FlatExport(
                    floor_number=floor.floor_number or "",
                    flat_number=flat.flat_number or "",
                    items=items,
                )
            )
    return flats


def build_workbook(db: Session, project_id: int, kind: ItemKind) -> tuple[bytes, str]:
    """Return the .xlsx bytes and a suggested filename for the project's report."""
    project = _load_project(db, project_id, kind)
    if project is None:
        raise NotFoundError("Project not found.")

    flats = _collect_flats(project, kind)
    reference = project.name or f"Project-{project_id}"
    grid = build_grid(kind, building=project.name, reference=reference, unit="mm", flats=flats)
    return _to_xlsx(grid, kind, project_id, suffix="")


def build_workbook_long(db: Session, project_id: int, kind: ItemKind) -> tuple[bytes, str]:
    """Return the .xlsx bytes for the long / import-template format (one row per item)."""
    project = _load_project(db, project_id, kind)
    if project is None:
        raise NotFoundError("Project not found.")

    flats = _collect_flats(project, kind)
    reference = project.name or f"Project-{project_id}"
    grid = build_long_grid(kind, building=project.name, reference=reference, flats=flats)
    return _to_xlsx(grid, kind, project_id, suffix="-template")


def _raw_dimensions(kind: ItemKind, item: object) -> dict[str, float | None]:
    """Add back any deducted door tolerance so the sheet shows what a surveyor
    would actually measure — mirrors the web app's MeasurementDialog."""
    if kind is ItemKind.DOOR:
        height = getattr(item, "height", None)
        width = getattr(item, "width", None)
        return {
            "height": None if height is None else height + (item.height_tolerance or 0),
            "width": None if width is None else width + (item.width_tolerance or 0),
        }
    return {a: getattr(item, a, None) for a in _ATTRS[kind]}


def _collect_site_flats(project: Project, kind: ItemKind) -> list[SiteFlatExport]:
    type_attr = _TYPE_ATTR[kind]
    subtask_fields = [t.field for t in site_sheet_subtasks(kind)]
    flats: list[SiteFlatExport] = []
    for floor in project.floors:
        for flat in floor.flats:
            items: dict[str, SiteItemExport] = {}
            source = flat.doors if kind is ItemKind.DOOR else flat.frames
            for item in source:
                code = getattr(item, type_attr)
                if not code:
                    continue
                items[code] = SiteItemExport(
                    dimensions=_raw_dimensions(kind, item),
                    dispatched_on=item.dispatched_on,
                    pending_reasons_builder=item.pending_reasons_builder,
                    pending_reasons_carpenter=item.pending_reasons_carpenter,
                    opening_side=getattr(item, "opening_side", None),
                    frame_style=getattr(item, "frame_style", None),
                    checklist={f: bool(getattr(item, f)) for f in subtask_fields},
                )
            flats.append(
                SiteFlatExport(
                    floor_number=floor.floor_number or "", flat_number=flat.flat_number or "",
                    items=items,
                )
            )
    return flats


def _collect_site_standards(db: Session, project_id: int, kind: ItemKind) -> list[SiteStandardRow]:
    """The project's per-type defaults, straight off the two setting cards the
    web app edits. Doors get their standard tolerance, frames their Standard
    Frame setting and wall width."""
    if kind is ItemKind.DOOR:
        card = tolerance_service.read_card(db, project_id)
        addons = rate_service.door_addons_map(db, project_id)
        return [
            SiteStandardRow(
                type_code=t.door_type,
                height_tolerance=t.height_tolerance,
                width_tolerance=t.width_tolerance,
                has_polish=bool(addon.has_polish) if (addon := addons.get(t.door_type)) else False,
            )
            for t in card.tolerances
        ]
    card = standard_frame_service.read_card(db, project_id)
    return [
        SiteStandardRow(
            type_code=s.frame_type,
            standard_enabled=s.is_enabled,
            standard_wall_width=s.wall_width,
        )
        for s in card.standard_frames
    ]


def build_site_workbook(db: Session, project_id: int, kind: ItemKind) -> tuple[bytes, str]:
    """The offline field app's seed file: one row per item with current
    dimensions, classification, dispatch status and installation checklist
    state, plus a second `Standards` sheet carrying the project's per-type
    defaults so the app can apply them with no network."""
    project = _load_project(db, project_id, kind)
    if project is None:
        raise NotFoundError("Project not found.")

    flats = _collect_site_flats(project, kind)
    grid = build_site_grid(kind, flats=flats)
    standards = build_site_standards_grid(kind, _collect_site_standards(db, project_id, kind))
    slug = "site-sheet-doors" if kind is ItemKind.DOOR else "site-sheet-frames"

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Site Sheet"
    for row in grid:
        worksheet.append(row)
    # Second sheet, never re-imported. It sits after the item rows so every
    # header-driven reader (ours and the field app's) still resolves the item
    # sheet first — see site_sheet._resolve_sheet_name.
    standards_sheet = workbook.create_sheet(SITE_STANDARDS_TITLE)
    for row in standards:
        standards_sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue(), f"{slug}-{project_id}.xlsx"


def build_frame_standard_workbook(db: Session, project_id: int) -> tuple[bytes, str]:
    """Frames only: one row per frame with its Standard/Wall-to-Wall/Half
    classification and wall width. A new, standalone export — does not
    change build_workbook, build_workbook_long or build_site_workbook."""
    project = _load_project(db, project_id, ItemKind.FRAME)
    if project is None:
        raise NotFoundError("Project not found.")

    rows: list[FrameStandardRow] = []
    for floor in project.floors:
        for flat in floor.flats:
            for frame in flat.frames:
                if not frame.frame_type:
                    continue
                rows.append(
                    FrameStandardRow(
                        floor_number=floor.floor_number or "",
                        flat_number=flat.flat_number or "",
                        type_code=frame.frame_type,
                        frame_style=frame.frame_style,
                        wall_width=frame.wall_width,
                        unit=frame.unit,
                    )
                )

    grid = build_frame_standard_grid(rows)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Frame Standard"
    for row in grid:
        worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue(), f"frame-standard-report-{project_id}.xlsx"


def _to_xlsx(
    grid: list[list[object]], kind: ItemKind, project_id: int, *, suffix: str
) -> tuple[bytes, str]:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = _SHEET_TITLE[kind]
    for row in grid:
        worksheet.append(row)

    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()

    slug = "building-plan" if kind is ItemKind.DOOR else "frame-report"
    return buffer.getvalue(), f"{slug}{suffix}-{project_id}.xlsx"
