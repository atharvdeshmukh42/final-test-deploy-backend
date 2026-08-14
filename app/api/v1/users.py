from fastapi import APIRouter, status

from app.api.auth_deps import RequireSupervisor
from app.api.deps import DbSession, Pagination
from app.schemas.auth import PasswordReset, UserCreate, UserListItem, UserRead, UserUpdate
from app.schemas.common import MessageResponse, Page
from app.services import user_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=Page[UserListItem])
def list_users(db: DbSession, page: Pagination, actor: RequireSupervisor) -> Page[UserListItem]:
    """Admins see everyone; supervisors see only the site staff they appointed."""
    items, total = user_service.list_for(db, actor, skip=page.skip, limit=page.limit)
    return Page[UserListItem](items=items, total=total, skip=page.skip, limit=page.limit)


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user(payload: UserCreate, db: DbSession, actor: RequireSupervisor) -> UserRead:
    """Admins create supervisors or site staff; supervisors create only site staff."""
    user = user_service.create_for(db, actor, payload)
    return UserRead.model_validate(user)


@router.patch("/{user_id}", response_model=UserRead)
def update_user(
    user_id: int, payload: UserUpdate, db: DbSession, actor: RequireSupervisor
) -> UserRead:
    """Admins edit anyone; supervisors edit only their own site staff."""
    user = user_service.update_for(db, actor, user_id, payload)
    return UserRead.model_validate(user)


@router.post("/{user_id}/reset-password", response_model=MessageResponse)
def reset_password(
    user_id: int, payload: PasswordReset, db: DbSession, actor: RequireSupervisor
) -> MessageResponse:
    """Set a new password for another user. Admins reset anyone; supervisors
    reset any site staff. The target's existing sessions are revoked."""
    user_service.reset_password(db, actor, user_id, payload.new_password)
    return MessageResponse(message="Password reset.")
