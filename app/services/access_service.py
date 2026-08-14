"""Per-project tool access, for every role.

Admin is the only unconditional bypass — full access to every tool on every
project, no row, ever needed. Every other role (supervisor, store, accounts,
site-staff) has a portfolio-wide default per tool, stored in
RoleAccessDefault and editable by admin from the global Access page (one row
per role, seeded by migration to match this feature's original historical
behavior — supervisor edits everything; store only edits the store tools;
accounts only edits payment; site-staff starts with nothing but can always
send to production). Admin can additionally override any of those defaults
for a specific user on a specific project via a ProjectStaffAccess row —
that's the per-project exception layer, on top of the portfolio-wide
default: "restrict or expand what this one supervisor/store/accounts/
site-staff person can do on this one project."

Two shapes of tool:
- LEVEL_TOOLS: a real view/edit split (project, rates, tolerances,
  mortise_locks, store, specifications, payment) — AccessLevel.NONE/VIEW/EDIT.
- FLAG_TOOLS: already a pure yes/no (activity, reports are read-only
  surfaces with no separate edit concept; send_to_production is a one-shot
  action, not a resource) — plain booleans.

A missing field (None) on a ProjectStaffAccess row — including no row at
all — means "not overridden here, use the role default." Never confuse that
with an explicit AccessLevel.NONE / False, which is a real, admin-chosen
restriction.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.domain.enums import AccessLevel, Role
from app.models import Project, ProjectStaffAccess, RoleAccessDefault, User

LEVEL_TOOLS: tuple[str, ...] = (
    "project",
    "rates",
    "tolerances",
    "mortise_locks",
    "store",
    "specifications",
    "payment",
)
FLAG_TOOLS: tuple[str, ...] = ("activity", "reports", "send_to_production")

_FLAG_COLUMN: dict[str, str] = {
    "activity": "can_view_activity",
    "reports": "can_view_reports",
    "send_to_production": "can_send_to_production",
}

NON_ADMIN_ROLES: tuple[Role, ...] = (Role.SUPERVISOR, Role.STORE, Role.ACCOUNTS, Role.SITE_STAFF)

# Seed values for the migration — also the fallback if a role's row is ever
# somehow missing, so a lookup failure degrades to "no access" rather than
# raising mid-request.
SEED_LEVEL_DEFAULTS: dict[Role, dict[str, AccessLevel]] = {
    Role.SUPERVISOR: dict.fromkeys(LEVEL_TOOLS, AccessLevel.EDIT),
    Role.STORE: {**dict.fromkeys(LEVEL_TOOLS, AccessLevel.NONE), "store": AccessLevel.EDIT},
    Role.ACCOUNTS: {**dict.fromkeys(LEVEL_TOOLS, AccessLevel.NONE), "payment": AccessLevel.EDIT},
    Role.SITE_STAFF: dict.fromkeys(LEVEL_TOOLS, AccessLevel.NONE),
}
SEED_FLAG_DEFAULTS: dict[Role, dict[str, bool]] = {
    Role.SUPERVISOR: dict.fromkeys(FLAG_TOOLS, True),
    Role.STORE: dict.fromkeys(FLAG_TOOLS, True),
    Role.ACCOUNTS: dict.fromkeys(FLAG_TOOLS, True),
    # Site-staff defaults to nothing, including send_to_production — that one
    # flips to True per-project the moment they're actually assigned (see
    # project_service.set_staff, which sets it explicitly on their new grant
    # row), not by role default. Someone never assigned that way — or later
    # removed — has no row and stays locked out.
    Role.SITE_STAFF: dict.fromkeys(FLAG_TOOLS, False),
}


def _row(db: Session, user: User, project_id: int) -> ProjectStaffAccess | None:
    return db.get(ProjectStaffAccess, (project_id, user.id))


def _role_default(db: Session, role: Role | str) -> RoleAccessDefault | None:
    # `role` may be a genuine Role (e.g. from a FastAPI path param) or the
    # plain str the User ORM model actually stores — StrEnum compares and
    # looks up identically either way, so no .value coercion needed.
    return db.get(RoleAccessDefault, role)


def effective_level(db: Session, user: User, project_id: int, tool: str) -> AccessLevel:
    if user.role == Role.ADMIN:
        return AccessLevel.EDIT
    row = _row(db, user, project_id)
    value = getattr(row, f"{tool}_level", None) if row else None
    if value is not None:
        return AccessLevel(value)
    default = _role_default(db, user.role)
    if default is not None:
        return AccessLevel(getattr(default, f"{tool}_level"))
    return SEED_LEVEL_DEFAULTS.get(user.role, {}).get(tool, AccessLevel.NONE)


def effective_flag(db: Session, user: User, project_id: int, tool: str) -> bool:
    if user.role == Role.ADMIN:
        return True
    row = _row(db, user, project_id)
    value = getattr(row, _FLAG_COLUMN[tool], None) if row else None
    if value is not None:
        return bool(value)
    default = _role_default(db, user.role)
    if default is not None:
        return bool(getattr(default, _FLAG_COLUMN[tool]))
    return SEED_FLAG_DEFAULTS.get(user.role, {}).get(tool, False)


def can_view(db: Session, user: User, project_id: int, tool: str) -> bool:
    if tool in LEVEL_TOOLS:
        return effective_level(db, user, project_id, tool) != AccessLevel.NONE
    return effective_flag(db, user, project_id, tool)


def can_edit(db: Session, user: User, project_id: int, tool: str) -> bool:
    if tool in LEVEL_TOOLS:
        return effective_level(db, user, project_id, tool) == AccessLevel.EDIT
    return effective_flag(db, user, project_id, tool)


def require_view(db: Session, user: User, project_id: int, tool: str) -> None:
    if not can_view(db, user, project_id, tool):
        raise PermissionDeniedError()


def require_edit(db: Session, user: User, project_id: int, tool: str) -> None:
    if not can_edit(db, user, project_id, tool):
        raise PermissionDeniedError()


def my_access(db: Session, user: User, project_id: int) -> dict[str, AccessLevel | bool]:
    """Everything the calling user can do on this project — the level tools
    as AccessLevel, the flag tools as bool. Drives the frontend's per-tool
    UI gating."""
    result: dict[str, AccessLevel | bool] = {
        f"{tool}_level": effective_level(db, user, project_id, tool) for tool in LEVEL_TOOLS
    }
    result.update(
        {_FLAG_COLUMN[tool]: effective_flag(db, user, project_id, tool) for tool in FLAG_TOOLS}
    )
    return result


# --- per-project overrides: only people who actually have one ----------------


def access_rows(db: Session, project: Project) -> list[tuple[User, ProjectStaffAccess]]:
    """Only people who already have a project-specific override here — never
    the full portfolio roster. Assigned site-staff always have a row (created
    the moment they're assigned, see project_service.set_staff), so they
    naturally appear the instant they join the project; a supervisor/store/
    accounts user only appears once an admin has actually granted them an
    exception via override_candidates + update_access below."""
    rows = db.execute(
        select(ProjectStaffAccess, User)
        .join(User, ProjectStaffAccess.user_id == User.id)
        .where(ProjectStaffAccess.project_id == project.id)
        .order_by(User.full_name, User.username)
    ).all()
    return [(u, access) for access, u in rows]


def override_candidates(db: Session, project: Project) -> list[User]:
    """Who could still be added as a project-specific exception: assigned
    site-staff (in practice already covered by access_rows, but included for
    completeness — e.g. a row that was somehow deleted) plus every
    supervisor/store/accounts user portfolio-wide, minus whoever's already
    listed in access_rows."""
    already = {u.id for u, _ in access_rows(db, project)}
    assigned_staff = [u for u in project.staff if u.role == Role.SITE_STAFF]
    back_office = db.scalars(
        select(User)
        .where(User.role.in_([Role.SUPERVISOR.value, Role.STORE.value, Role.ACCOUNTS.value]))
        .order_by(User.full_name, User.username)
    ).all()
    candidates = [*assigned_staff, *back_office]
    seen: set[int] = set()
    result = []
    for u in candidates:
        if u.id in already or u.id in seen:
            continue
        seen.add(u.id)
        result.append(u)
    return result


def update_access(
    db: Session, project_id: int, user_id: int, updates: dict[str, object]
) -> ProjectStaffAccess:
    access = db.get(ProjectStaffAccess, (project_id, user_id))
    if access is None:
        access = ProjectStaffAccess(project_id=project_id, user_id=user_id)
        db.add(access)
    level_fields = {f"{tool}_level" for tool in LEVEL_TOOLS}
    flag_fields = set(_FLAG_COLUMN.values())
    for field, value in updates.items():
        if value is None:
            continue
        if field in level_fields:
            setattr(access, field, AccessLevel(value).value)
        elif field in flag_fields:
            setattr(access, field, bool(value))
    db.commit()
    db.refresh(access)
    return access


def remove_access(db: Session, project_id: int, user_id: int) -> None:
    access = db.get(ProjectStaffAccess, (project_id, user_id))
    if access is not None:
        db.delete(access)
        db.commit()


# --- global role defaults -----------------------------------------------------


def _ensure_seeded(db: Session) -> None:
    """The 0031 migration seeds these 4 rows in any DB created through
    alembic, but tests (and any other path that builds the schema straight
    from the models) never run migrations — self-heal here instead of
    depending on migration history to have run."""
    existing = {r.role for r in db.scalars(select(RoleAccessDefault)).all()}
    missing = [role for role in NON_ADMIN_ROLES if role.value not in existing]
    if not missing:
        return
    for role in missing:
        db.add(RoleAccessDefault(
            role=role.value,
            **{
                f"{tool}_level": SEED_LEVEL_DEFAULTS[role][tool].value for tool in LEVEL_TOOLS
            },
            **{_FLAG_COLUMN[tool]: SEED_FLAG_DEFAULTS[role][tool] for tool in FLAG_TOOLS},
        ))
    db.commit()


def list_role_defaults(db: Session) -> list[RoleAccessDefault]:
    _ensure_seeded(db)
    order = {r.value: i for i, r in enumerate(NON_ADMIN_ROLES)}
    rows = list(db.scalars(select(RoleAccessDefault)).all())
    rows.sort(key=lambda r: order.get(r.role, len(order)))
    return rows


def update_role_default(db: Session, role: Role, updates: dict[str, object]) -> RoleAccessDefault:
    _ensure_seeded(db)
    default = db.get(RoleAccessDefault, role)
    if default is None:
        raise NotFoundError("No default row for this role.")
    level_fields = {f"{tool}_level" for tool in LEVEL_TOOLS}
    flag_fields = set(_FLAG_COLUMN.values())
    for field, value in updates.items():
        if value is None:
            continue
        if field in level_fields:
            setattr(default, field, AccessLevel(value).value)
        elif field in flag_fields:
            setattr(default, field, bool(value))
    db.commit()
    db.refresh(default)
    return default
