from fastapi import APIRouter, Depends

from app.api.auth_deps import get_current_user, require_roles
from app.api.v1 import (
    access,
    auth,
    contractors,
    expenses,
    exports,
    health,
    imports,
    items,
    meta,
    production,
    projects,
    replacements,
    reports,
    store,
    users,
)
from app.domain.enums import Role

api_router = APIRouter(prefix="/api/v1")

# --- Public: no authentication ------------------------------------------------
api_router.include_router(health.router)
api_router.include_router(auth.router)

# --- Authenticated: any signed-in role ---------------------------------------
# The dependency is attached to the router, not to individual endpoints, so a
# route added here is protected by default. This inverts the prototype, where
# every one of the 21 endpoints was reachable by anyone.
authenticated = APIRouter(dependencies=[Depends(get_current_user)])
authenticated.include_router(meta.router)
authenticated.include_router(items.doors_router)
authenticated.include_router(items.frames_router)
# Reporting a replacement/mis-fit against a door or frame — same "no project_id
# in the path" shape as the two routers above, for the same reason.
authenticated.include_router(replacements.item_router)

# Reading project data is available to every role, including site staff.
authenticated.include_router(projects.read_router)

# Project "tools" (edit, rates, tolerances, mortise locks, payment, reports,
# send-to-production): admin/supervisor pass by role, a site-staff member
# needs the matching per-project grant — each endpoint checks this itself via
# access_service, so it can't be enforced at the router level like the rest
# of this file. See app/services/access_service.py.
authenticated.include_router(projects.tool_router)
# Store (catalog, dispatch, utilization, summary): all scoped to one project
# and gated by the "store" tool's edit level, checked per-endpoint.
authenticated.include_router(store.tool_router)
# Expenses: any project member can submit/view, reviewing needs edit-level
# access on the "payment" tool — checked per-endpoint, same as store above.
authenticated.include_router(expenses.router)
# Replacements: any project member can list/report/close, reviewing (accept,
# reject, choose the fix) and marking a remake sent need edit-level access on
# the "payment" tool — same reasoning and gating as expenses above.
authenticated.include_router(replacements.project_router)
authenticated.include_router(replacements.site_items_router)
authenticated.include_router(reports.router)
authenticated.include_router(production.router)

# User management self-gates per endpoint: changing your own password is open to
# any signed-in user, while listing/creating/editing users is supervisor+ (a
# supervisor is scoped to their own site staff). So it mounts here, not under a
# blanket admin gate.
authenticated.include_router(users.router)
# Global access defaults: every endpoint is admin-only, checked per-endpoint
# like the rest of this file's per-endpoint-gated routers.
authenticated.include_router(access.router)

# --- Supervisor and above ----------------------------------------------------
supervisor = APIRouter(
    dependencies=[Depends(require_roles(Role.ADMIN, Role.SUPERVISOR))]
)
supervisor.include_router(projects.write_router)
supervisor.include_router(imports.router)
supervisor.include_router(exports.router)
# Contractors are supervisor+admin; site staff never see them.
supervisor.include_router(contractors.router)

api_router.include_router(authenticated)
api_router.include_router(supervisor)
