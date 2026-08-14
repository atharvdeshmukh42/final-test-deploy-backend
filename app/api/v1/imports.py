from fastapi import APIRouter, File, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.auth_deps import CurrentUser
from app.api.deps import DbSession
from app.core.config import settings
from app.core.exceptions import NotFoundError, UploadTooLargeError
from app.core.rate_limit import IMPORT_LIMIT, limiter
from app.crud import project as project_crud
from app.domain.enums import ItemKind
from app.domain.excel.dynamic import parse_dynamic
from app.domain.excel.long import parse_long
from app.domain.excel.reader import (
    ZipGuardConfig,
    validate_content_type,
    validate_filename,
)
from app.domain.excel.site_sheet import parse_site_sheet
from app.domain.excel.spec import ImportMode
from app.schemas.common import ImportSummary
from app.services import dispatch_service, import_service, site_import_service

router = APIRouter(prefix="/projects/{project_id}/imports", tags=["imports"])

_CHUNK = 64 * 1024


def _guard_config() -> ZipGuardConfig:
    return ZipGuardConfig(
        max_entries=settings.MAX_ZIP_ENTRIES,
        max_uncompressed_bytes=settings.MAX_UNCOMPRESSED_BYTES,
        max_compression_ratio=settings.MAX_COMPRESSION_RATIO,
        max_rows=settings.MAX_IMPORT_ROWS,
        max_cols=settings.MAX_IMPORT_COLS,
    )


async def _read_limited(file: UploadFile) -> bytes:
    """Read in chunks so an oversized upload is rejected before it is buffered whole."""
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(_CHUNK):
        total += len(chunk)
        if total > settings.MAX_UPLOAD_BYTES:
            raise UploadTooLargeError(
                f"The file exceeds the {settings.MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def _prepare_upload(project_id: int, file: UploadFile, db: DbSession) -> bytes:
    if project_crud.get(db, project_id) is None:
        raise NotFoundError("Project not found.")
    validate_filename(file.filename)
    validate_content_type(file.content_type)
    return await _read_limited(file)


async def _run_dispatch(
    project_id: int, kind: ItemKind, file: UploadFile, db: DbSession, actor: CurrentUser
) -> ImportSummary:
    """Dispatch: a normalised one-row-per-item sheet that marks existing doors or
    frames as dispatched/delivered on the given date. Idempotent."""
    data = await _prepare_upload(project_id, file, db)
    result = await run_in_threadpool(parse_long, data, _guard_config())
    return await run_in_threadpool(
        dispatch_service.apply_dispatch,
        db, project_id=project_id, kind=kind, result=result, actor=actor,
    )


async def _run_dynamic_import(
    project_id: int, mode: ImportMode, file: UploadFile, db: DbSession
) -> ImportSummary:
    """Building plan and frame report: the layout is inferred from the file's own
    header rows, since the planner's exports vary column-for-column per project."""
    data = await _prepare_upload(project_id, file, db)
    result = await run_in_threadpool(parse_dynamic, data, _guard_config(), mode)
    return await run_in_threadpool(
        import_service.apply, db, project_id=project_id, mode=mode, result=result
    )


async def _run_site_sheet(
    project_id: int, kind: ItemKind, file: UploadFile, db: DbSession, actor: CurrentUser
) -> ImportSummary:
    """The offline field app's completed sheet: measurements (Measurement phase
    only) and installation checklist flags (dispatched items only). Never
    creates items."""
    data = await _prepare_upload(project_id, file, db)
    result = await run_in_threadpool(parse_site_sheet, data, _guard_config(), kind)
    return await run_in_threadpool(
        site_import_service.apply_site_sheet,
        db, project_id=project_id, kind=kind, result=result, actor=actor,
    )


@router.post("/building-plan", response_model=ImportSummary)
@limiter.limit(IMPORT_LIMIT)
async def import_building_plan(
    request: Request,
    response: Response,
    project_id: int,
    db: DbSession,
    file: UploadFile = File(...),
) -> ImportSummary:
    return await _run_dynamic_import(project_id, ImportMode.CREATE_DOORS, file, db)


@router.post("/frame-plan", response_model=ImportSummary)
@limiter.limit(IMPORT_LIMIT)
async def import_frame_plan(
    request: Request,
    response: Response,
    project_id: int,
    db: DbSession,
    file: UploadFile = File(...),
) -> ImportSummary:
    return await _run_dynamic_import(project_id, ImportMode.CREATE_FRAMES, file, db)


@router.post("/dispatch-doors", response_model=ImportSummary)
@limiter.limit(IMPORT_LIMIT)
async def import_door_dispatch(
    request: Request,
    response: Response,
    project_id: int,
    db: DbSession,
    user: CurrentUser,
    file: UploadFile = File(...),
) -> ImportSummary:
    return await _run_dispatch(project_id, ItemKind.DOOR, file, db, user)


@router.post("/dispatch-frames", response_model=ImportSummary)
@limiter.limit(IMPORT_LIMIT)
async def import_frame_dispatch(
    request: Request,
    response: Response,
    project_id: int,
    db: DbSession,
    user: CurrentUser,
    file: UploadFile = File(...),
) -> ImportSummary:
    return await _run_dispatch(project_id, ItemKind.FRAME, file, db, user)


@router.post("/site-sheet-doors", response_model=ImportSummary)
@limiter.limit(IMPORT_LIMIT)
async def import_site_sheet_doors(
    request: Request,
    response: Response,
    project_id: int,
    db: DbSession,
    user: CurrentUser,
    file: UploadFile = File(...),
) -> ImportSummary:
    return await _run_site_sheet(project_id, ItemKind.DOOR, file, db, user)


@router.post("/site-sheet-frames", response_model=ImportSummary)
@limiter.limit(IMPORT_LIMIT)
async def import_site_sheet_frames(
    request: Request,
    response: Response,
    project_id: int,
    db: DbSession,
    user: CurrentUser,
    file: UploadFile = File(...),
) -> ImportSummary:
    return await _run_site_sheet(project_id, ItemKind.FRAME, file, db, user)
