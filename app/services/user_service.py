"""User management with role-scoped visibility and permissions.

The hierarchy is admin → supervisor → site staff. An admin manages everyone
and appoints supervisors; a supervisor appoints and manages the whole site-staff
workforce (regardless of who first appointed them) but cannot touch supervisors
or admins; site staff manage no one. Passwords are set at creation and can only
be reset by a higher authority. All of that policy lives here so the endpoints
stay thin and the rules are in one place.
"""

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.core.security import hash_password
from app.crud import user as crud
from app.domain.enums import Role
from app.models import User
from app.schemas.auth import UserCreate, UserListItem, UserUpdate
from app.services import auth_service


def to_list_item(user: User) -> UserListItem:
    manager = user.manager
    return UserListItem(
        id=user.id,
        username=user.username,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        manager_id=user.manager_id,
        last_login_at=user.last_login_at,
        manager_name=(manager.full_name or manager.username) if manager else None,
        staff_count=sum(1 for s in user.staff if s.role == Role.SITE_STAFF),
        assigned_project_count=len(user.assigned_projects),
    )


def list_for(db: Session, actor: User, *, skip: int, limit: int) -> tuple[list[UserListItem], int]:
    if actor.role == Role.ADMIN:
        users, total = crud.list_all(db, skip=skip, limit=limit)
    elif actor.role == Role.SUPERVISOR:
        # A supervisor manages the whole site-staff workforce, not only their own.
        users, total = crud.list_site_staff(db, skip=skip, limit=limit)
    else:
        raise PermissionDeniedError()
    return [to_list_item(u) for u in users], total


def create_for(db: Session, actor: User, payload: UserCreate) -> User:
    if actor.role == Role.ADMIN:
        # An admin appoints supervisors, site staff, and the two back-office
        # roles (store, accounts) — but not other admins.
        if payload.role not in (Role.SUPERVISOR, Role.SITE_STAFF, Role.STORE, Role.ACCOUNTS):
            raise PermissionDeniedError(
                "Admins can create supervisors, site staff, store or accounts users."
            )
        manager_id = None
    elif actor.role == Role.SUPERVISOR:
        # A supervisor can only appoint site staff, and they report to them.
        if payload.role != Role.SITE_STAFF:
            raise PermissionDeniedError("Supervisors can only add site staff.")
        manager_id = actor.id
    else:
        raise PermissionDeniedError()

    if crud.get_by_username_or_email(db, payload.username, payload.email) is not None:
        raise ConflictError("That username or email is already registered.")

    user = User(
        username=payload.username,
        email=payload.email,
        full_name=payload.full_name,
        role=payload.role,
        manager_id=manager_id,
        hashed_password=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def assignable_staff(db: Session, actor: User) -> list[User]:
    """Site staff the actor may put on a project. Both admins and supervisors
    can assign any site-staff member."""
    if actor.role in (Role.ADMIN, Role.SUPERVISOR):
        return crud.all_site_staff(db)
    raise PermissionDeniedError()


def update_for(db: Session, actor: User, user_id: int, payload: UserUpdate) -> User:
    target = crud.get(db, user_id)
    if target is None:
        raise NotFoundError("User not found.")

    if actor.role == Role.ADMIN:
        pass  # An admin may edit anyone.
    elif actor.role == Role.SUPERVISOR:
        # A supervisor may edit any site staff — but never a supervisor/admin,
        # and never a role.
        if target.role != Role.SITE_STAFF:
            raise NotFoundError("User not found.")
        if payload.role is not None and payload.role != target.role:
            raise PermissionDeniedError("Supervisors cannot change a user's role.")
    else:
        raise PermissionDeniedError()

    data = payload.model_dump(exclude_none=True)
    if target.id == actor.id and data.get("is_active") is False:
        raise ConflictError("You cannot deactivate your own account.")
    for field, value in data.items():
        setattr(target, field, value)

    db.commit()
    db.refresh(target)
    return target


def reset_password(db: Session, actor: User, user_id: int, new_password: str) -> User:
    """Set a new password on someone else's account.

    Only a higher authority may do this: an admin can reset anyone; a supervisor
    can reset any site-staff member. The user's existing sessions are revoked so
    a leaked or forgotten password can't keep an old login alive.
    """
    target = crud.get(db, user_id)
    if target is None:
        raise NotFoundError("User not found.")

    if actor.role == Role.ADMIN:
        pass  # An admin may reset anyone.
    elif actor.role == Role.SUPERVISOR:
        # Supervisors reset site staff only; supervisors/admins are hidden.
        if target.role != Role.SITE_STAFF:
            raise NotFoundError("User not found.")
    else:
        raise PermissionDeniedError()

    target.hashed_password = hash_password(new_password)
    auth_service.revoke_all_sessions(db, target.id)
    db.commit()
    db.refresh(target)
    return target
