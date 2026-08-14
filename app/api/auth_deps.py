from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from app.api.deps import DbSession
from app.core.exceptions import AuthenticationError, PermissionDeniedError
from app.core.security import InvalidTokenError, csrf_tokens_match, decode_access_token
from app.domain.enums import Role
from app.models import User

ACCESS_COOKIE = "erp_access"
REFRESH_COOKIE = "erp_refresh"
CSRF_COOKIE = "erp_csrf"
CSRF_HEADER = "X-CSRF-Token"

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_current_user(request: Request, db: DbSession) -> User:
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        # Bearer is accepted for API clients and tooling.
        header = request.headers.get("Authorization", "")
        if header.lower().startswith("bearer "):
            token = header[7:].strip()

    if not token:
        raise AuthenticationError()

    try:
        payload = decode_access_token(token)
    except InvalidTokenError as exc:
        # Deliberately uniform: expired, malformed and forged all look alike.
        raise AuthenticationError() from exc

    user = db.get(User, int(payload.get("sub", 0)))
    if user is None or not user.is_active:
        raise AuthenticationError()

    # Cookie auth is ambient, so state-changing requests need a matching CSRF token.
    if (
        request.method not in _SAFE_METHODS
        and request.cookies.get(ACCESS_COOKIE)
        and not csrf_tokens_match(
            request.cookies.get(CSRF_COOKIE), request.headers.get(CSRF_HEADER)
        )
    ):
        raise PermissionDeniedError("Missing or invalid CSRF token.")

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: Role) -> Callable[[User], User]:
    allowed = {r.value for r in roles}

    def dependency(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise PermissionDeniedError()
        return user

    return dependency


RequireAdmin = Annotated[User, Depends(require_roles(Role.ADMIN))]
RequireSupervisor = Annotated[User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR))]
# Money/material review gates: admin and supervisor can always review (see
# access_service's "supervisor and admin can do everything"), plus the
# back-office role that owns that domain.
RequireAccountsReview = Annotated[
    User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR, Role.ACCOUNTS))
]
RequireStoreReview = Annotated[
    User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR, Role.STORE))
]
