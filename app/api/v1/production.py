from fastapi import APIRouter
from pydantic import BaseModel

from app.api.auth_deps import CurrentUser
from app.api.deps import DbSession
from app.core.exceptions import NotFoundError
from app.services import access_service, production_service

router = APIRouter(tags=["production"])


class ProductionResult(BaseModel):
    message: str
    updated_count: int


@router.put("/flats/{flat_id}/send-to-production", response_model=ProductionResult)
def send_flat(flat_id: int, db: DbSession, actor: CurrentUser) -> ProductionResult:
    project_id = production_service.project_id_of_flat(db, flat_id)
    if project_id is None:
        raise NotFoundError("Flat not found.")
    access_service.require_edit(db, actor, project_id, "send_to_production")
    count = production_service.send_flat_to_production(db, flat_id)
    return ProductionResult(
        message=f"Moved {count} item(s) into the Installation phase.", updated_count=count
    )


@router.put("/projects/{project_id}/send-to-production", response_model=ProductionResult)
def send_project(project_id: int, db: DbSession, actor: CurrentUser) -> ProductionResult:
    access_service.require_edit(db, actor, project_id, "send_to_production")
    count = production_service.send_project_to_production(db, project_id)
    return ProductionResult(
        message=f"Moved {count} item(s) across the project into the Installation phase.",
        updated_count=count,
    )
