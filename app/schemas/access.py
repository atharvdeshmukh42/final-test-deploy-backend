from app.domain.enums import AccessLevel
from app.schemas.common import ORMModel, StrictModel
from app.schemas.project import StaffRef


class ProjectAccessRead(ORMModel):
    """The effective tool access a caller (or another user) has on one
    project — resolved from any explicit override plus the role default.
    See ProjectStaffAccess / access_service.my_access."""

    project_level: AccessLevel
    rates_level: AccessLevel
    tolerances_level: AccessLevel
    mortise_locks_level: AccessLevel
    store_level: AccessLevel
    specifications_level: AccessLevel
    payment_level: AccessLevel
    can_view_activity: bool
    can_view_reports: bool
    can_send_to_production: bool


class StaffAccessRow(StrictModel):
    """One user with an explicit project-specific override, plus their role
    — the role is what the un-overridden tools still fall back to, so the
    UI can show it alongside each grant."""

    user: StaffRef
    role: str
    access: ProjectAccessRead


class StaffAccessCandidate(StrictModel):
    """Someone who could be added as a project-specific exception but isn't
    one yet — no row, running purely on their role's default."""

    user: StaffRef
    role: str


class StaffAccessList(StrictModel):
    rows: list[StaffAccessRow]
    candidates: list[StaffAccessCandidate]


class StaffAccessUpdate(StrictModel):
    """Partial override — only the fields present are changed. None always
    means "leave as-is," never "clear to the role default" (there's no way
    to un-set a single field once overridden; dial it back to whichever
    level matches the role default instead, or remove the whole override)."""

    project_level: AccessLevel | None = None
    rates_level: AccessLevel | None = None
    tolerances_level: AccessLevel | None = None
    mortise_locks_level: AccessLevel | None = None
    store_level: AccessLevel | None = None
    specifications_level: AccessLevel | None = None
    payment_level: AccessLevel | None = None
    can_view_activity: bool | None = None
    can_view_reports: bool | None = None
    can_send_to_production: bool | None = None


class RoleAccessDefaultRead(ORMModel):
    """The portfolio-wide default level/flag for one role, on every tool —
    what every ProjectStaffAccess row falls back to when nothing's been
    overridden. See RoleAccessDefault / access_service.list_role_defaults."""

    role: str
    project_level: AccessLevel
    rates_level: AccessLevel
    tolerances_level: AccessLevel
    mortise_locks_level: AccessLevel
    store_level: AccessLevel
    specifications_level: AccessLevel
    payment_level: AccessLevel
    can_view_activity: bool
    can_view_reports: bool
    can_send_to_production: bool


class RoleAccessDefaultList(StrictModel):
    rows: list[RoleAccessDefaultRead]


class RoleAccessDefaultUpdate(StrictModel):
    """Partial update to one role's portfolio-wide defaults — only the
    fields present are changed."""

    project_level: AccessLevel | None = None
    rates_level: AccessLevel | None = None
    tolerances_level: AccessLevel | None = None
    mortise_locks_level: AccessLevel | None = None
    store_level: AccessLevel | None = None
    specifications_level: AccessLevel | None = None
    payment_level: AccessLevel | None = None
    can_view_activity: bool | None = None
    can_view_reports: bool | None = None
    can_send_to_production: bool | None = None
