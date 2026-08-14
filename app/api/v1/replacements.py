"""A door/frame owed a replacement.

Two route shapes, matching the rest of the API:
- Item-level report/photo routes (`/doors/{id}/replacements`,
  `/frames/{id}/replacements`) carry no project_id — same shape as
  items.py's measurement/installation routes, which resolve their project
  internally and rely on the router-level auth dependency only.
- Project-level routes (`/projects/{id}/replacements/...`) use the same
  staff-membership guard as expenses.py, since they list/manage a resource
  scoped to one project. Reviewing and marking a remake sent are office
  decisions, gated on edit access to the "payment" tool — same tool expense
  review uses, since both are money-adjacent sign-offs. Reporting, attaching
  a photo, closing (the fitter's own "it's done") and adding an on-site item
  are open to any project member, same as expenses.create.
"""

import uuid
from pathlib import Path

from fastapi import APIRouter, File, UploadFile

from app.api.auth_deps import CurrentUser
from app.api.deps import DbSession
from app.core.config import settings
from app.core.exceptions import NotFoundError, UnsupportedFileTypeError, UploadTooLargeError
from app.crud import project as project_crud
from app.domain.enums import ItemKind, Role
from app.schemas.item import DoorRead, FrameRead
from app.schemas.replacement import (
    AddItemOnSiteCreate,
    ReplacementCreate,
    ReplacementRead,
    ReplacementReview,
)
from app.services import access_service, project_service, replacement_service

item_router = APIRouter(tags=["replacements"])
project_router = APIRouter(prefix="/projects/{project_id}/replacements", tags=["replacements"])
site_items_router = APIRouter(prefix="/projects/{project_id}/flats", tags=["replacements"])

_IMAGE_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
_CHUNK = 64 * 1024


def _guard(db: DbSession, actor: CurrentUser, project_id: int) -> None:
    """404s (not 403) for a site-staff member off the project — same as
    expenses.py, so an unassigned user can't probe project ids."""
    project = project_crud.get_with_staff(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    if actor.role == Role.SITE_STAFF and not project_service.staff_can_access(project, actor):
        raise NotFoundError("Project not found.")


@item_router.post("/doors/{door_id}/replacements", response_model=ReplacementRead)
def report_door_replacement(
    door_id: int, payload: ReplacementCreate, db: DbSession, actor: CurrentUser
) -> ReplacementRead:
    project_id = replacement_service.project_id_of_item(db, ItemKind.DOOR, door_id)
    return ReplacementRead.model_validate(
        replacement_service.report(db, project_id, ItemKind.DOOR, door_id, payload, actor)
    )


@item_router.post("/frames/{frame_id}/replacements", response_model=ReplacementRead)
def report_frame_replacement(
    frame_id: int, payload: ReplacementCreate, db: DbSession, actor: CurrentUser
) -> ReplacementRead:
    project_id = replacement_service.project_id_of_item(db, ItemKind.FRAME, frame_id)
    return ReplacementRead.model_validate(
        replacement_service.report(db, project_id, ItemKind.FRAME, frame_id, payload, actor)
    )


@project_router.get("", response_model=list[ReplacementRead])
def list_replacements(project_id: int, db: DbSession, actor: CurrentUser) -> list[ReplacementRead]:
    _guard(db, actor, project_id)
    return [
        ReplacementRead.model_validate(r)
        for r in replacement_service.list_for_project(db, project_id)
    ]


@project_router.post("/{replacement_id}/photo", response_model=ReplacementRead)
async def upload_replacement_photo(
    project_id: int, replacement_id: int, db: DbSession, actor: CurrentUser,
    file: UploadFile = File(...),
) -> ReplacementRead:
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

    directory = Path(settings.UPLOAD_DIR) / "replacements"
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{replacement_id}-{uuid.uuid4().hex[:8]}{ext}"
    (directory / filename).write_bytes(b"".join(chunks))

    row = replacement_service.set_photo(
        db, project_id, replacement_id, f"replacements/{filename}"
    )
    return ReplacementRead.model_validate(row)


@project_router.post("/{replacement_id}/review", response_model=ReplacementRead)
def review_replacement(
    project_id: int,
    replacement_id: int,
    payload: ReplacementReview,
    db: DbSession,
    actor: CurrentUser,
) -> ReplacementRead:
    if project_crud.get(db, project_id) is None:
        raise NotFoundError("Project not found.")
    access_service.require_edit(db, actor, project_id, "payment")
    return ReplacementRead.model_validate(
        replacement_service.review(db, project_id, replacement_id, payload, actor)
    )


@project_router.post("/{replacement_id}/sent", response_model=ReplacementRead)
def mark_replacement_sent(
    project_id: int, replacement_id: int, db: DbSession, actor: CurrentUser
) -> ReplacementRead:
    if project_crud.get(db, project_id) is None:
        raise NotFoundError("Project not found.")
    access_service.require_edit(db, actor, project_id, "payment")
    return ReplacementRead.model_validate(
        replacement_service.mark_sent(db, project_id, replacement_id, None, actor)
    )


@project_router.post("/{replacement_id}/closed", response_model=ReplacementRead)
def mark_replacement_closed(
    project_id: int, replacement_id: int, db: DbSession, actor: CurrentUser
) -> ReplacementRead:
    _guard(db, actor, project_id)
    return ReplacementRead.model_validate(
        replacement_service.mark_closed(db, project_id, replacement_id, actor)
    )


@site_items_router.post("/{flat_id}/items", response_model=DoorRead | FrameRead)
def add_item_on_site(
    project_id: int, flat_id: int, payload: AddItemOnSiteCreate, db: DbSession, actor: CurrentUser
) -> DoorRead | FrameRead:
    _guard(db, actor, project_id)
    item = replacement_service.add_item_on_site(db, project_id, flat_id, payload, actor)
    if payload.kind is ItemKind.DOOR:
        return DoorRead.model_validate(item)
    return FrameRead.model_validate(item)
