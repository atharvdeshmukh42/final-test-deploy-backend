"""Portfolio-wide role defaults (app/services/access_service.py's
list_role_defaults/update_role_default) — the global Access page's "Default
access by role" grid."""


class TestListRoleDefaults:
    def test_admin_sees_all_four_roles_with_seeded_values(self, admin_client):
        r = admin_client.get("/api/v1/access/role-defaults")
        assert r.status_code == 200, r.text
        rows = {row["role"]: row for row in r.json()["rows"]}
        assert set(rows) == {"supervisor", "store", "accounts", "site_staff"}

        assert rows["supervisor"]["rates_level"] == "edit"
        assert rows["supervisor"]["payment_level"] == "edit"

        assert rows["store"]["store_level"] == "edit"
        assert rows["store"]["rates_level"] == "none"

        assert rows["accounts"]["payment_level"] == "edit"
        assert rows["accounts"]["store_level"] == "none"

        assert rows["site_staff"]["rates_level"] == "none"
        # Site-staff's send_to_production flips to True per-project via the
        # explicit row set_staff creates on assignment, not by role default.
        assert rows["site_staff"]["can_send_to_production"] is False

    def test_non_admin_forbidden(self, supervisor_client, staff_client):
        assert supervisor_client.get("/api/v1/access/role-defaults").status_code == 403


class TestUpdateRoleDefault:
    def test_admin_changes_supervisor_default_and_it_applies_project_wide(
        self, admin_client, supervisor_user, db_session
    ):
        from fastapi.testclient import TestClient

        from app.api.auth_deps import CSRF_COOKIE, CSRF_HEADER
        from app.main import app
        from app.models import Project
        from tests.conftest import PASSWORD

        project = Project(name="Default Test Tower")
        db_session.add(project)
        db_session.commit()
        db_session.refresh(project)

        supervisor = TestClient(app)
        r = supervisor.post(
            "/api/v1/auth/login", json={"username": "supervisor", "password": PASSWORD}
        )
        assert r.status_code == 200, r.text
        supervisor.headers[CSRF_HEADER] = supervisor.cookies.get(CSRF_COOKIE)

        rate_payload = {"rates": [{"item_kind": "door", "type_code": "D1", "price_paise": 1000}]}

        # Before: supervisor edits rates by default, no override anywhere.
        assert supervisor.put(f"/api/v1/projects/{project.id}/rates", json=rate_payload).status_code == 200

        r = admin_client.patch(
            "/api/v1/access/role-defaults/supervisor", json={"rates_level": "view"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["rates_level"] == "view"

        # After: every supervisor, on every project with no override, drops
        # to view — no per-project row was touched.
        assert supervisor.get(f"/api/v1/projects/{project.id}/rates").status_code == 200
        r = supervisor.put(f"/api/v1/projects/{project.id}/rates", json=rate_payload)
        assert r.status_code == 403

    def test_per_project_override_still_wins_over_the_new_default(
        self, admin_client, supervisor_user, db_session
    ):
        from fastapi.testclient import TestClient

        from app.api.auth_deps import CSRF_COOKIE, CSRF_HEADER
        from app.main import app
        from app.models import Project
        from tests.conftest import PASSWORD

        project = Project(name="Override Beats Default Tower")
        db_session.add(project)
        db_session.commit()
        db_session.refresh(project)

        admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{supervisor_user.id}",
            json={"rates_level": "edit"},
        )
        admin_client.patch(
            "/api/v1/access/role-defaults/supervisor", json={"rates_level": "none"}
        )

        c = TestClient(app)
        r = c.post("/api/v1/auth/login", json={"username": "supervisor", "password": PASSWORD})
        assert r.status_code == 200, r.text
        c.headers[CSRF_HEADER] = c.cookies.get(CSRF_COOKIE)

        r = c.put(
            f"/api/v1/projects/{project.id}/rates",
            json={"rates": [{"item_kind": "door", "type_code": "D1", "price_paise": 1000}]},
        )
        assert r.status_code == 200, r.text

    def test_non_admin_forbidden(self, supervisor_client):
        r = supervisor_client.patch(
            "/api/v1/access/role-defaults/supervisor", json={"rates_level": "view"}
        )
        assert r.status_code == 403

    def test_admin_role_has_no_default_row(self, admin_client):
        r = admin_client.patch(
            "/api/v1/access/role-defaults/admin", json={"rates_level": "view"}
        )
        assert r.status_code == 404
