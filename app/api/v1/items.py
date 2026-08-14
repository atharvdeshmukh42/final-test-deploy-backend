"""Door and frame mutation routes.

Two thin URL surfaces over one service. Note there is deliberately no raw
`phase` or `status` setter: status is derived from the sub-task checklist and
phase is owned by the production service, so neither can be forced directly.
"""

from fastapi import APIRouter

from app.api.auth_deps import CurrentUser
from app.api.deps import DbSession
from app.domain.enums import ItemKind
from app.schemas.event import ItemEventRead
from app.schemas.item import (
    DoorInstallationUpdate,
    DoorMeasurementUpdate,
    DoorRead,
    FrameInstallationUpdate,
    FrameMeasurementUpdate,
    FrameRead,
    PendingReasonUpdate,
)
from app.services import event_service, item_service
from app.services.item_service import DOOR, FRAME

doors_router = APIRouter(prefix="/doors", tags=["doors"])
frames_router = APIRouter(prefix="/frames", tags=["frames"])


@doors_router.put("/{door_id}/measurements", response_model=DoorRead)
def update_door_measurements(
    door_id: int, payload: DoorMeasurementUpdate, db: DbSession, user: CurrentUser
) -> DoorRead:
    item = item_service.update_measurements(db, DOOR, door_id, payload, actor=user)
    return DoorRead.model_validate(item)


@doors_router.put("/{door_id}/pending-reasons", response_model=DoorRead)
def update_door_pending_reasons(
    door_id: int, payload: PendingReasonUpdate, db: DbSession, user: CurrentUser
) -> DoorRead:
    item = item_service.update_pending_reasons(
        db, DOOR, door_id, payload.pending_reasons, category="builder", actor=user
    )
    return DoorRead.model_validate(item)


@doors_router.put("/{door_id}/pending-reasons-carpenter", response_model=DoorRead)
def update_door_pending_reasons_carpenter(
    door_id: int, payload: PendingReasonUpdate, db: DbSession, user: CurrentUser
) -> DoorRead:
    item = item_service.update_pending_reasons(
        db, DOOR, door_id, payload.pending_reasons, category="carpenter", actor=user
    )
    return DoorRead.model_validate(item)


@doors_router.put("/{door_id}/installation", response_model=DoorRead)
def update_door_installation(
    door_id: int, payload: DoorInstallationUpdate, db: DbSession, user: CurrentUser
) -> DoorRead:
    item = item_service.update_installation(db, DOOR, door_id, payload, actor=user)
    return DoorRead.model_validate(item)


@doors_router.get("/{door_id}/history", response_model=list[ItemEventRead])
def read_door_history(door_id: int, db: DbSession) -> list[ItemEventRead]:
    return [
        ItemEventRead.model_validate(e)
        for e in event_service.item_timeline(db, ItemKind.DOOR, door_id)
    ]


@frames_router.put("/{frame_id}/measurements", response_model=FrameRead)
def update_frame_measurements(
    frame_id: int, payload: FrameMeasurementUpdate, db: DbSession, user: CurrentUser
) -> FrameRead:
    item = item_service.update_measurements(db, FRAME, frame_id, payload, actor=user)
    return FrameRead.model_validate(item)


@frames_router.put("/{frame_id}/pending-reasons", response_model=FrameRead)
def update_frame_pending_reasons(
    frame_id: int, payload: PendingReasonUpdate, db: DbSession, user: CurrentUser
) -> FrameRead:
    item = item_service.update_pending_reasons(
        db, FRAME, frame_id, payload.pending_reasons, category="builder", actor=user
    )
    return FrameRead.model_validate(item)


@frames_router.put("/{frame_id}/pending-reasons-carpenter", response_model=FrameRead)
def update_frame_pending_reasons_carpenter(
    frame_id: int, payload: PendingReasonUpdate, db: DbSession, user: CurrentUser
) -> FrameRead:
    item = item_service.update_pending_reasons(
        db, FRAME, frame_id, payload.pending_reasons, category="carpenter", actor=user
    )
    return FrameRead.model_validate(item)


@frames_router.put("/{frame_id}/installation", response_model=FrameRead)
def update_frame_installation(
    frame_id: int, payload: FrameInstallationUpdate, db: DbSession, user: CurrentUser
) -> FrameRead:
    item = item_service.update_installation(db, FRAME, frame_id, payload, actor=user)
    return FrameRead.model_validate(item)


@frames_router.get("/{frame_id}/history", response_model=list[ItemEventRead])
def read_frame_history(frame_id: int, db: DbSession) -> list[ItemEventRead]:
    return [
        ItemEventRead.model_validate(e)
        for e in event_service.item_timeline(db, ItemKind.FRAME, frame_id)
    ]
