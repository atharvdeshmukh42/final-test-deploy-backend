import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AuthenticationError
from app.core.security import (
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models import RefreshToken, User

logger = logging.getLogger(__name__)

# A single generic message for every failure mode, so the endpoint cannot be
# used to discover which usernames exist.
_GENERIC_FAILURE = "Incorrect username or password."


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def get_by_username(db: Session, username: str) -> User | None:
    return db.scalars(select(User).where(User.username == username)).one_or_none()


def authenticate(db: Session, username: str, password: str) -> User:
    user = get_by_username(db, username)

    if user is None:
        # Spend comparable time so timing does not reveal account existence.
        verify_password(password, hash_password(secrets.token_urlsafe(16)))
        raise AuthenticationError(_GENERIC_FAILURE)

    locked_until = _as_utc(user.locked_until)
    if locked_until and locked_until > datetime.now(UTC):
        raise AuthenticationError(
            "This account is temporarily locked after repeated failed sign-ins."
        )

    if not verify_password(password, user.hashed_password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.LOGIN_MAX_FAILURES:
            user.locked_until = datetime.now(UTC) + timedelta(
                minutes=settings.LOGIN_LOCKOUT_MINUTES
            )
            logger.warning("Locked account %s after repeated failures", user.username)
        db.commit()
        raise AuthenticationError(_GENERIC_FAILURE)

    if not user.is_active:
        raise AuthenticationError(_GENERIC_FAILURE)

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = datetime.now(UTC)
    db.commit()
    return user


def issue_refresh_token(db: Session, user: User, *, family_id: str | None = None) -> str:
    token = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(token),
            family_id=family_id or secrets.token_urlsafe(16),
            expires_at=datetime.now(UTC)
            + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    db.commit()
    return token


def rotate_refresh_token(db: Session, token: str) -> tuple[User, str]:
    record = db.scalars(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    ).one_or_none()

    if record is None:
        raise AuthenticationError("Session expired. Please sign in again.")

    if record.revoked_at is not None:
        # A consumed token being replayed means it leaked: drop the whole family.
        logger.warning("Refresh token reuse detected for user %s", record.user_id)
        revoke_family(db, record.family_id)
        raise AuthenticationError("Session expired. Please sign in again.")

    if _as_utc(record.expires_at) < datetime.now(UTC):
        raise AuthenticationError("Session expired. Please sign in again.")

    user = db.get(User, record.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Session expired. Please sign in again.")

    record.revoked_at = datetime.now(UTC)
    db.commit()
    return user, issue_refresh_token(db, user, family_id=record.family_id)


def revoke_family(db: Session, family_id: str) -> None:
    now = datetime.now(UTC)
    for record in db.scalars(
        select(RefreshToken).where(
            RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None)
        )
    ):
        record.revoked_at = now
    db.commit()


def revoke_token(db: Session, token: str) -> None:
    record = db.scalars(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    ).one_or_none()
    if record is not None and record.revoked_at is None:
        record.revoked_at = datetime.now(UTC)
        db.commit()


def revoke_all_sessions(db: Session, user_id: int) -> None:
    """Revoke every live refresh token for a user. The caller commits."""
    now = datetime.now(UTC)
    for record in db.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
        )
    ):
        record.revoked_at = now
