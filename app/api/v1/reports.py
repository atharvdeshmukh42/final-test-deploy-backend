"""Project reports as downloadable PDFs: flags, installation, dispatch, measurement.

Read-only roll-ups of a project's live state. Admin/supervisor always have
access by role; a site-staff member needs the project's `can_view_reports`
grant (app/services/access_service.py).
"""

from fastapi import APIRouter, Response
from starlette.concurrency import run_in_threadpool

from app.api.auth_deps import CurrentUser
from app.api.deps import DbSession
from app.core.exceptions import NotFoundError
from app.crud import project as crud
from app.reports import project_reports, store_reports
from app.services import access_service, payout_service, store_service

router = APIRouter(prefix="/projects/{project_id}/report", tags=["reports"])

_BUILDERS = {
    "flags-builder": project_reports.builder_flag_report,
    "flags-carpenter": project_reports.carpenter_flag_report,
    "frame-standard": project_reports.frame_standard_report,
    "measurements-taken": project_reports.measurements_taken_report,
    "measurements-remaining": project_reports.measurements_remaining_report,
    "door-opening": project_reports.door_opening_report,
    "dispatch-done": project_reports.dispatch_done_report,
    "dispatch-remaining": project_reports.dispatch_remaining_report,
    "installation-stages": project_reports.installation_stages_report,
}

_STORE_BUILDERS = {
    "store-requirement": store_reports.material_requirement_report,
    "store-dispatch-log": store_reports.dispatch_log_report,
    "store-consumables": store_reports.consumables_report,
    "store-stock": store_reports.site_stock_report,
}


def _build(db: DbSession, project_id: int, kind: str) -> tuple[bytes, str]:
    project = crud.get_with_structure(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    # Installation pulls in the payment statement's fitting/money columns, and
    # the store reports pull in the store domain — both need `db`, not just
    # the structure-only `project` the plain builders take.
    if kind == "installation":
        data = project_reports.installation_report(
            project, payout_service.project_payment_view(db, project)
        )
    elif kind == "store-requirement":
        data = store_reports.material_requirement_report(
            project, store_service.material_requirement(db, project_id)
        )
    elif kind in _STORE_BUILDERS:
        data = _STORE_BUILDERS[kind](project, store_service.stock_summary(db, project_id))
    else:
        data = _BUILDERS[kind](project)
    return data, f"{kind}-report-{project_id}.pdf"


async def _pdf(db: DbSession, actor: CurrentUser, project_id: int, kind: str) -> Response:
    access_service.require_view(db, actor, project_id, "reports")
    data, filename = await run_in_threadpool(_build, db, project_id, kind)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/flags-builder.pdf")
async def builder_flag_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "flags-builder")


@router.get("/flags-carpenter.pdf")
async def carpenter_flag_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "flags-carpenter")


@router.get("/installation.pdf")
async def installation_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "installation")


@router.get("/frame-standard.pdf")
async def frame_standard_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "frame-standard")


@router.get("/measurements-taken.pdf")
async def measurements_taken_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "measurements-taken")


@router.get("/measurements-remaining.pdf")
async def measurements_remaining_report(
    project_id: int, db: DbSession, actor: CurrentUser
) -> Response:
    return await _pdf(db, actor, project_id, "measurements-remaining")


@router.get("/door-opening.pdf")
async def door_opening_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "door-opening")


@router.get("/dispatch-done.pdf")
async def dispatch_done_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "dispatch-done")


@router.get("/dispatch-remaining.pdf")
async def dispatch_remaining_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "dispatch-remaining")


@router.get("/installation-stages.pdf")
async def installation_stages_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "installation-stages")


@router.get("/store-requirement.pdf")
async def store_requirement_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "store-requirement")


@router.get("/store-dispatch-log.pdf")
async def store_dispatch_log_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "store-dispatch-log")


@router.get("/store-consumables.pdf")
async def store_consumables_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "store-consumables")


@router.get("/store-stock.pdf")
async def store_stock_report(project_id: int, db: DbSession, actor: CurrentUser) -> Response:
    return await _pdf(db, actor, project_id, "store-stock")
