from datetime import datetime

from pydantic import EmailStr, Field, field_validator

from app.core.security import validate_password_strength
from app.domain.enums import Role
from app.schemas.common import ORMModel, StrictModel


class LoginRequest(StrictModel):
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=1, max_length=128)


class UserRead(ORMModel):
    id: int
    username: str
    email: str
    full_name: str | None
    role: str
    is_active: bool
    manager_id: int | None = None
    last_login_at: datetime | None


class UserListItem(UserRead):
    """A user plus the labels the team page shows without a second request."""

    manager_name: str | None = None
    staff_count: int = 0
    assigned_project_count: int = 0


class UserCreate(StrictModel):
    username: str = Field(min_length=3, max_length=150, pattern=r"^[A-Za-z0-9._-]+$")
    email: EmailStr
    full_name: str | None = Field(default=None, max_length=255)
    password: str
    role: Role = Role.SITE_STAFF

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        validate_password_strength(v)
        return v


class UserUpdate(StrictModel):
    full_name: str | None = Field(default=None, max_length=255)
    role: Role | None = None
    is_active: bool | None = None


class PasswordReset(StrictModel):
    """A higher authority sets a new password on someone else's account.

    There's no current-password field: the whole point is that the target has
    lost access, and only an admin or supervisor can reach this.
    """

    new_password: str

    @field_validator("new_password")
    @classmethod
    def _strength(cls, v: str) -> str:
        validate_password_strength(v)
        return v
