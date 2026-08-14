"""Per-project store: item catalog, dispatch, utilization and summary.

Everything here is scoped to one project and gated by the "store" tool's
edit level — admin always passes, everyone else's level is their role
default (supervisor: edit; store: edit; accounts/site-staff: none) unless an
admin has overridden it for this project, same as rates/tolerances/mortise
locks (see access_service).
"""

import uuid
from pathlib import Path

from fastapi import APIRouter, File, UploadFile, status

from app.api.auth_deps import CurrentUser
from app.api.deps import DbSession
from app.core.config import settings
from app.core.exceptions import NotFoundError, UnsupportedFileTypeError, UploadTooLargeError
from app.crud import project as project_crud
from app.domain.enums import Role, StoreItemKind
from app.schemas.store import (
    DispatchCreate,
    DispatchRead,
    DispatchReturnCreate,
    MaterialRequirementSummary,
    StoreItemCreate,
    StoreItemRead,
    StoreItemUpdate,
    StoreRequestCreate,
    StoreRequestRead,
    StoreRequestReview,
    StoreSummary,
    UtilizationCardRead,
    UtilizationUpdate,
)
from app.services import access_service, project_service, store_service

tool_router = APIRouter(prefix="/projects/{project_id}/store", tags=["store"])

_CHUNK = 64 * 1024
_IMAGE_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def _guard(db: DbSession, actor: CurrentUser, project_id: int) -> None:
    access_service.require_edit(db, actor, project_id, "store")
    if project_crud.get(db, project_id) is None:
        raise NotFoundError("Project not found.")


def _request_guard(db: DbSession, actor: CurrentUser, project_id: int) -> None:
    """Submitting/viewing/cancelling a material request needs no "store" tool
    access — any site-staff member assigned to the project can, same rule as
    expenses. Reviewing (below) needs the "store" tool's edit level instead."""
    project = project_crud.get_with_staff(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    if actor.role == Role.SITE_STAFF and not project_service.staff_can_access(project, actor):
        raise NotFoundError("Project not found.")


# --- Catalog -------------------------------------------------------------------

@tool_router.get("/items", response_model=list[StoreItemRead])
def list_store_items(
    project_id: int,
    db: DbSession,
    actor: CurrentUser,
    kind: StoreItemKind | None = None,
    search: str | None = None,
) -> list[StoreItemRead]:
    # Reading the catalog needs no "store" tool access — a site-staff member
    # building a material request needs to see what's available to pick
    # from, same rule as _request_guard. Creating/editing/deleting items
    # stays edit-level-only (_guard, below).
    _request_guard(db, actor, project_id)
    return store_service.list_items(db, project_id, kind=kind, search=search)


@tool_router.post("/items", response_model=StoreItemRead, status_code=status.HTTP_201_CREATED)
def create_store_item(
    project_id: int, payload: StoreItemCreate, db: DbSession, actor: CurrentUser
) -> StoreItemRead:
    _guard(db, actor, project_id)
    return store_service.create_item(db, project_id, payload)


@tool_router.patch("/items/{item_id}", response_model=StoreItemRead)
def update_store_item(
    project_id: int, item_id: int, payload: StoreItemUpdate, db: DbSession, actor: CurrentUser
) -> StoreItemRead:
    _guard(db, actor, project_id)
    return store_service.update_item(db, project_id, item_id, payload)


@tool_router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_store_item(project_id: int, item_id: int, db: DbSession, actor: CurrentUser) -> None:
    _guard(db, actor, project_id)
    store_service.delete_item(db, project_id, item_id)


@tool_router.post("/items/{item_id}/image", response_model=StoreItemRead)
async def upload_store_item_image(
    project_id: int, item_id: int, db: DbSession, actor: CurrentUser, file: UploadFile = File(...)
) -> StoreItemRead:
    _guard(db, actor, project_id)
    ext = _IMAGE_EXTENSIONS.get(file.content_type or "")
    if ext is None:
        raise UnsupportedFileTypeError("Only JPEG, PNG or WebP images are accepted.")

    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(_CHUNK):
        total += len(chunk)
        if total > settings.MAX_UPLOAD_BYTES:
            raise UploadTooLargeError(
                f"The image exceeds the {settings.MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."
            )
        chunks.append(chunk)

    directory = Path(settings.UPLOAD_DIR) / "store_items"
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{item_id}-{uuid.uuid4().hex[:8]}{ext}"
    (directory / filename).write_bytes(b"".join(chunks))

    return store_service.set_item_image(db, project_id, item_id, f"store_items/{filename}")


# --- Dispatch / utilization / summary ------------------------------------------

@tool_router.get("/dispatches", response_model=list[DispatchRead])
def list_dispatches(project_id: int, db: DbSession, actor: CurrentUser) -> list[DispatchRead]:
    # Read-only — any assigned site-staff member can see what's already been
    # sent, same as the catalog. Only creating a dispatch is management-only.
    _request_guard(db, actor, project_id)
    return store_service.list_dispatches(db, project_id)


@tool_router.post(
    "/dispatches", response_model=DispatchRead, status_code=status.HTTP_201_CREATED
)
def create_dispatch(
    project_id: int, payload: DispatchCreate, db: DbSession, actor: CurrentUser
) -> DispatchRead:
    _guard(db, actor, project_id)
    return store_service.create_dispatch(db, project_id, payload, actor)


@tool_router.post(
    "/dispatches/{dispatch_id}/lines/{line_id}/return", response_model=DispatchRead
)
def return_dispatch_line(
    project_id: int,
    dispatch_id: int,
    line_id: int,
    payload: DispatchReturnCreate,
    db: DbSession,
    actor: CurrentUser,
) -> DispatchRead:
    # Same management-only gate as sending a dispatch in the first place.
    _guard(db, actor, project_id)
    return store_service.return_dispatch_line(
        db, project_id, dispatch_id, line_id, payload.quantity, payload.note, actor
    )


@tool_router.get("/utilization", response_model=UtilizationCardRead)
def read_utilization(project_id: int, db: DbSession, actor: CurrentUser) -> UtilizationCardRead:
    _request_guard(db, actor, project_id)
    return store_service.read_utilization(db, project_id)


@tool_router.put("/utilization", response_model=UtilizationCardRead)
def update_utilization(
    project_id: int, payload: UtilizationUpdate, db: DbSession, actor: CurrentUser
) -> UtilizationCardRead:
    _guard(db, actor, project_id)
    return store_service.update_utilization(db, project_id, payload)


@tool_router.get("/summary", response_model=StoreSummary)
def read_summary(project_id: int, db: DbSession, actor: CurrentUser) -> StoreSummary:
    _request_guard(db, actor, project_id)
    return store_service.stock_summary(db, project_id)


@tool_router.get("/requirement", response_model=MaterialRequirementSummary)
def read_requirement(project_id: int, db: DbSession, actor: CurrentUser) -> MaterialRequirementSummary:
    # Same broad read access as /summary — any assigned staff member can see
    # what the whole project still needs, not just Store/admin/supervisor.
    _request_guard(db, actor, project_id)
    return store_service.material_requirement(db, project_id)


# --- Material requests: site-staff requests, store dispatches -----------------

@tool_router.get("/requests", response_model=list[StoreRequestRead])
def list_requests(project_id: int, db: DbSession, actor: CurrentUser) -> list[StoreRequestRead]:
    _request_guard(db, actor, project_id)
    return store_service.list_requests(db, project_id)


@tool_router.post(
    "/requests", response_model=StoreRequestRead, status_code=status.HTTP_201_CREATED
)
def create_request(
    project_id: int, payload: StoreRequestCreate, db: DbSession, actor: CurrentUser
) -> StoreRequestRead:
    _request_guard(db, actor, project_id)
    return store_service.create_request(db, project_id, payload, actor)


@tool_router.post("/requests/{request_id}/review", response_model=StoreRequestRead)
def review_request(
    project_id: int,
    request_id: int,
    payload: StoreRequestReview,
    db: DbSession,
    actor: CurrentUser,
) -> StoreRequestRead:
    """Same "store" edit level as dispatching directly — the store tool's
    per-project override now covers review too, so an admin can restrict a
    specific Store/Supervisor user's review access on one project."""
    _guard(db, actor, project_id)
    return store_service.review_request(
        db, project_id, request_id, payload.decision, payload.note, actor
    )


@tool_router.delete("/requests/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_request(project_id: int, request_id: int, db: DbSession, actor: CurrentUser) -> None:
    _request_guard(db, actor, project_id)
    store_service.delete_request(db, project_id, request_id, actor)
