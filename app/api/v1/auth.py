from fastapi import APIRouter, Request, Response

from app.api.auth_deps import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    CurrentUser,
)
from app.api.deps import DbSession
from app.core.config import settings
from app.core.exceptions import AuthenticationError
from app.core.rate_limit import LOGIN_LIMIT, limiter
from app.core.security import create_access_token, generate_csrf_token
from app.schemas.auth import LoginRequest, UserRead
from app.schemas.common import MessageResponse
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

_REFRESH_PATH = "/api/v1/auth"


def _set_session_cookies(response: Response, *, access: str, refresh: str) -> None:
    common = {
        "httponly": True,
        "secure": settings.COOKIE_SECURE,
        "samesite": settings.COOKIE_SAMESITE,
        "domain": settings.COOKIE_DOMAIN,
    }
    response.set_cookie(
        ACCESS_COOKIE,
        access,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
        **common,
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600,
        path=_REFRESH_PATH,
        **common,
    )
    # Readable by JS on purpose: the client echoes it back in the X-CSRF-Token header.
    response.set_cookie(
        CSRF_COOKIE,
        generate_csrf_token(),
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600,
        path="/",
        httponly=False,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
    )


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/", domain=settings.COOKIE_DOMAIN)
    response.delete_cookie(REFRESH_COOKIE, path=_REFRESH_PATH, domain=settings.COOKIE_DOMAIN)
    response.delete_cookie(CSRF_COOKIE, path="/", domain=settings.COOKIE_DOMAIN)


@router.post("/login", response_model=UserRead)
@limiter.limit(LOGIN_LIMIT)
def login(
    request: Request, payload: LoginRequest, response: Response, db: DbSession
) -> UserRead:
    user = auth_service.authenticate(db, payload.username, payload.password)
    _set_session_cookies(
        response,
        access=create_access_token(user_id=user.id, role=user.role),
        refresh=auth_service.issue_refresh_token(db, user),
    )
    return UserRead.model_validate(user)


@router.post("/refresh", response_model=UserRead)
def refresh(request: Request, response: Response, db: DbSession) -> UserRead:
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise AuthenticationError("Session expired. Please sign in again.")

    user, new_refresh = auth_service.rotate_refresh_token(db, token)
    _set_session_cookies(
        response,
        access=create_access_token(user_id=user.id, role=user.role),
        refresh=new_refresh,
    )
    return UserRead.model_validate(user)


@router.post("/logout", response_model=MessageResponse)
def logout(request: Request, response: Response, db: DbSession) -> MessageResponse:
    token = request.cookies.get(REFRESH_COOKIE)
    if token:
        auth_service.revoke_token(db, token)
    _clear_session_cookies(response)
    return MessageResponse(message="Signed out.")


@router.get("/me", response_model=UserRead)
def read_me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)
