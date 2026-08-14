"""Every route must be authenticated unless it is explicitly public.

This is the guard against the prototype's core failing: all 21 endpoints were
reachable by anyone. Adding a route without an auth dependency fails here.
"""

import pytest

from app.main import app

PUBLIC_ROUTES = {
    ("GET", "/api/v1/health"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
}

_PLACEHOLDERS = {
    "project_id": "1",
    "flat_id": "1",
    "door_id": "1",
    "frame_id": "1",
    "user_id": "1",
    "contractor_id": "1",
}


def _api_routes():
    """Read the resolved API surface from the OpenAPI schema.

    The router tree nests included routers and stores paths without their parent
    prefix, so walking it by hand is easy to get silently wrong.
    """
    return sorted(
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/api/")
        for method in operations
        if method.upper() not in {"HEAD", "OPTIONS"}
    )


def _concrete(path: str) -> str:
    for name, value in _PLACEHOLDERS.items():
        path = path.replace("{" + name + "}", value)
    return path


def test_the_route_table_was_discovered():
    routes = _api_routes()
    assert len(routes) >= 15, f"only found {routes}"


@pytest.mark.parametrize(("method", "path"), _api_routes())
def test_every_route_is_public_by_allowlist_or_requires_auth(client, method, path):
    if (method, path) in PUBLIC_ROUTES:
        return

    response = client.request(method, _concrete(path), json={})
    assert response.status_code == 401, (
        f"{method} {path} returned {response.status_code} without credentials; "
        "it must either require authentication or be added to PUBLIC_ROUTES."
    )


class TestRoleMatrix:
    def test_site_staff_can_read_projects(self, staff_client):
        assert staff_client.get("/api/v1/projects").status_code == 200

    def test_site_staff_cannot_create_a_project(self, staff_client):
        r = staff_client.post("/api/v1/projects", json={"name": "Nope"})
        assert r.status_code == 403

    def test_site_staff_cannot_import(self, staff_client):
        r = staff_client.post(
            "/api/v1/projects/1/imports/building-plan",
            files={"file": ("x.xlsx", b"data", "application/octet-stream")},
        )
        assert r.status_code == 403

    def test_site_staff_without_grant_cannot_send_to_production(
        self, staff_client, staff_user, db_session
    ):
        """Assigned to the project, but no ProjectStaffAccess grant yet — see
        tests/test_project_access.py for the full grant/revoke matrix."""
        from app.models import Flat, Floor, Project

        project = Project(name="Tower")
        db_session.add(project)
        db_session.commit()
        floor = Floor(project_id=project.id, floor_number="1")
        db_session.add(floor)
        db_session.commit()
        flat = Flat(floor_id=floor.id, flat_number="101")
        db_session.add(flat)
        project.staff.append(staff_user)
        db_session.commit()

        r = staff_client.put(f"/api/v1/flats/{flat.id}/send-to-production")
        assert r.status_code == 403

    def test_site_staff_cannot_manage_users(self, staff_client):
        assert staff_client.get("/api/v1/users").status_code == 403

    def test_supervisor_can_create_a_project(self, supervisor_client):
        r = supervisor_client.post("/api/v1/projects", json={"name": "Supervisor Tower"})
        assert r.status_code == 201

    def test_supervisor_can_list_their_staff(self, supervisor_client):
        # Supervisors manage their own site staff, so the users list is open to
        # them — scoped to that staff, verified in test_users.py.
        assert supervisor_client.get("/api/v1/users").status_code == 200

    def test_admin_can_manage_users(self, admin_client):
        assert admin_client.get("/api/v1/users").status_code == 200

    def test_admin_can_create_a_project(self, admin_client):
        r = admin_client.post("/api/v1/projects", json={"name": "Admin Tower"})
        assert r.status_code == 201

    def test_every_role_can_read_meta(self, staff_client):
        assert staff_client.get("/api/v1/meta/installation").status_code == 200
