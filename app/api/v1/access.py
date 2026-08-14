"""Global, portfolio-wide access defaults — admin only. See
app/services/access_service.py for how these combine with per-project
overrides (ProjectStaffAccess, managed under /projects/{id}/staff-access).
"""

from fastapi import APIRouter

from app.api.auth_deps import RequireAdmin
from app.api.deps import DbSession
from app.domain.enums import Role
from app.schemas.access import RoleAccessDefaultList, RoleAccessDefaultRead, RoleAccessDefaultUpdate
from app.services import access_service

router = APIRouter(prefix="/access", tags=["access"])


@router.get("/role-defaults", response_model=RoleAccessDefaultList)
def list_role_defaults(db: DbSession, actor: RequireAdmin) -> RoleAccessDefaultList:
    return RoleAccessDefaultList(
        rows=[RoleAccessDefaultRead.model_validate(r) for r in access_service.list_role_defaults(db)]
    )


@router.patch("/role-defaults/{role}", response_model=RoleAccessDefaultRead)
def update_role_default(
    role: Role, payload: RoleAccessDefaultUpdate, db: DbSession, actor: RequireAdmin
) -> RoleAccessDefaultRead:
    updated = access_service.update_role_default(
        db, role, payload.model_dump(exclude_unset=True)
    )
    return RoleAccessDefaultRead.model_validate(updated)
