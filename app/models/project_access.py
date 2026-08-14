from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base


class ProjectStaffAccess(Base):
    """A per-project access override for one user of any non-admin role.

    Admin is the only unconditional bypass — full access to every tool on
    every project, never needs a row (see access_service). Every other role
    (supervisor, store, accounts, site-staff) has a default level per tool
    that matches its historical behavior; a row here overrides those
    defaults for one project. Every field is nullable with NO default: NULL
    means "not overridden here, use the role default" — never confuse that
    with an explicit AccessLevel.NONE, which is a real, admin-chosen
    restriction. A row may exist with only some fields set; the rest still
    fall back to the role default.
    """

    __tablename__ = "project_staff_access"

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )

    # Tri-state (AccessLevel: 'none' | 'view' | 'edit') tools — a real
    # view/edit split. See access_service.LEVEL_TOOLS.
    project_level: Mapped[str | None] = mapped_column(String(4))
    rates_level: Mapped[str | None] = mapped_column(String(4))
    tolerances_level: Mapped[str | None] = mapped_column(String(4))
    mortise_locks_level: Mapped[str | None] = mapped_column(String(4))
    store_level: Mapped[str | None] = mapped_column(String(4))
    specifications_level: Mapped[str | None] = mapped_column(String(4))
    payment_level: Mapped[str | None] = mapped_column(String(4))

    # Plain flags — already pure read surfaces, or a one-shot action, no
    # view/edit split. See access_service.FLAG_TOOLS.
    can_view_activity: Mapped[bool | None] = mapped_column(Boolean)
    can_view_reports: Mapped[bool | None] = mapped_column(Boolean)
    can_send_to_production: Mapped[bool | None] = mapped_column(Boolean)


class RoleAccessDefault(Base):
    """The portfolio-wide default level/flag for one role, on every tool —
    what ProjectStaffAccess falls back to when nothing's been overridden for
    a given project. Admin-editable from the global Access page; one row per
    non-admin role, always present (seeded by migration), never NULL — this
    IS the fallback, so there's nothing further for it to fall back to.
    """

    __tablename__ = "role_access_defaults"

    role: Mapped[str] = mapped_column(String(16), primary_key=True)

    project_level: Mapped[str] = mapped_column(String(4), nullable=False)
    rates_level: Mapped[str] = mapped_column(String(4), nullable=False)
    tolerances_level: Mapped[str] = mapped_column(String(4), nullable=False)
    mortise_locks_level: Mapped[str] = mapped_column(String(4), nullable=False)
    store_level: Mapped[str] = mapped_column(String(4), nullable=False)
    specifications_level: Mapped[str] = mapped_column(String(4), nullable=False)
    payment_level: Mapped[str] = mapped_column(String(4), nullable=False)

    can_view_activity: Mapped[bool] = mapped_column(Boolean, nullable=False)
    can_view_reports: Mapped[bool] = mapped_column(Boolean, nullable=False)
    can_send_to_production: Mapped[bool] = mapped_column(Boolean, nullable=False)
