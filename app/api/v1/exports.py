from fastapi import APIRouter, Response
from starlette.concurrency import run_in_threadpool

from app.api.deps import DbSession
from app.domain.enums import ItemKind
from app.services import export_service

router = APIRouter(prefix="/projects/{project_id}/export", tags=["exports"])

_XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _export(builder, project_id: int, kind: ItemKind, db: DbSession) -> Response:
    data, filename = await run_in_threadpool(builder, db, project_id, kind)
    return Response(
        content=data,
        media_type=_XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/building-plan")
async def export_building_plan(project_id: int, db: DbSession) -> Response:
    return await _export(export_service.build_workbook, project_id, ItemKind.DOOR, db)


@router.get("/frame-report")
async def export_frame_report(project_id: int, db: DbSession) -> Response:
    return await _export(export_service.build_workbook, project_id, ItemKind.FRAME, db)


@router.get("/building-plan-template")
async def export_building_plan_template(project_id: int, db: DbSession) -> Response:
    return await _export(export_service.build_workbook_long, project_id, ItemKind.DOOR, db)


@router.get("/frame-report-template")
async def export_frame_report_template(project_id: int, db: DbSession) -> Response:
    return await _export(export_service.build_workbook_long, project_id, ItemKind.FRAME, db)


@router.get("/site-sheet-doors")
async def export_site_sheet_doors(project_id: int, db: DbSession) -> Response:
    return await _export(export_service.build_site_workbook, project_id, ItemKind.DOOR, db)


@router.get("/site-sheet-frames")
async def export_site_sheet_frames(project_id: int, db: DbSession) -> Response:
    return await _export(export_service.build_site_workbook, project_id, ItemKind.FRAME, db)


@router.get("/frame-standard")
async def export_frame_standard(project_id: int, db: DbSession) -> Response:
    data, filename = await run_in_threadpool(
        export_service.build_frame_standard_workbook, db, project_id
    )
    return Response(
        content=data,
        media_type=_XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
