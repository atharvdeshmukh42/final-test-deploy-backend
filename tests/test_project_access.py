"""Per-project tool access, for every role (app/services/access_service.py).

Admin always has full access by role, unconditionally. Every other role
(supervisor, store, accounts, site-staff) has a default level per tool
matching its historical, role-wide behavior; an admin can override any of
those defaults for a specific user on a specific project from the People &
Access page.
"""

import pytest
from fastapi.testclient import TestClient

from app.api.auth_deps import CSRF_COOKIE, CSRF_HEADER
from app.domain.enums import AccessLevel
from app.main import app
from app.models import Flat, Floor, Project
from tests.conftest import PASSWORD


def _login_as(username: str) -> TestClient:
    """A second, independently-authenticated client against the same app/db as
    the `client` fixture. admin_client/staff_client can't be used in the same
    test — they share one TestClient (and cookie jar) via the `client`
    fixture, so signing in as one silently switches the other's session too.
    `app` here already has get_db overridden to the test's db_session by
    whichever of `client`/`admin_client`/`staff_client` the test also depends
    on, so this rides the same in-memory database."""
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    c.headers[CSRF_HEADER] = c.cookies.get(CSRF_COOKIE)
    return c


@pytest.fixture
def project(db_session) -> Project:
    p = Project(name="Tower", customer_name="Acme")
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


@pytest.fixture
def flat(db_session, project) -> Flat:
    floor = Floor(project_id=project.id, floor_number="1")
    db_session.add(floor)
    db_session.commit()
    f = Flat(floor_id=floor.id, flat_number="101")
    db_session.add(f)
    db_session.commit()
    db_session.refresh(f)
    return f


def _assign(db_session, project, user):
    project.staff.append(user)
    db_session.commit()


class TestUngrantedSiteStaff:
    """Assigned to the project, but no ProjectStaffAccess row: every tool
    endpoint should 403, exactly like an unassigned outsider would."""

    def test_cannot_read_rates(self, staff_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        assert staff_client.get(f"/api/v1/projects/{project.id}/rates").status_code == 403

    def test_cannot_write_tolerances(self, staff_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        r = staff_client.put(
            f"/api/v1/projects/{project.id}/tolerances",
            json={"tolerances": [{"door_type": "D1", "height_tolerance": 5}]},
        )
        assert r.status_code == 403

    def test_cannot_read_mortise_locks(self, staff_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        r = staff_client.get(f"/api/v1/projects/{project.id}/mortise-locks")
        assert r.status_code == 403

    def test_cannot_read_payment(self, staff_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        r = staff_client.get(f"/api/v1/projects/{project.id}/payment")
        assert r.status_code == 403

    def test_cannot_download_reports(self, staff_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        r = staff_client.get(f"/api/v1/projects/{project.id}/report/installation.pdf")
        assert r.status_code == 403

    def test_cannot_edit_project(self, staff_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        r = staff_client.patch(f"/api/v1/projects/{project.id}", json={"name": "Renamed"})
        assert r.status_code == 403

    def test_cannot_send_to_production(self, staff_client, staff_user, project, flat, db_session):
        _assign(db_session, project, staff_user)
        r = staff_client.put(f"/api/v1/flats/{flat.id}/send-to-production")
        assert r.status_code == 403

    # Reading the project's tolerance chart itself stays open to any signed-in
    # role — it's what fixes the "tolerance not deducted" preview bug, see
    # app/api/v1/projects.py:read_tolerances (on read_router, not tool_router).
    def test_can_still_read_tolerances(self, staff_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        r = staff_client.get(f"/api/v1/projects/{project.id}/tolerances")
        assert r.status_code == 200

    def test_my_access_is_all_none_or_false(self, staff_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        body = staff_client.get(f"/api/v1/projects/{project.id}/my-access").json()
        levels = {k: v for k, v in body.items() if k.endswith("_level")}
        flags = {k: v for k, v in body.items() if not k.endswith("_level")}
        assert all(v == AccessLevel.NONE.value for v in levels.values())
        assert not any(flags.values())


class TestGrantedSiteStaff:
    """Once an admin grants a specific tool, only that tool opens up."""

    def test_admin_grants_rates_and_staff_can_then_use_it(
        self, admin_client, staff_user, project, db_session
    ):
        _assign(db_session, project, staff_user)
        staff = _login_as("staff")
        assert staff.get(f"/api/v1/projects/{project.id}/rates").status_code == 403

        r = admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{staff_user.id}",
            json={"rates_level": "edit"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["access"]["rates_level"] == "edit"

        assert staff.get(f"/api/v1/projects/{project.id}/rates").status_code == 200
        # A grant for one tool never implies another.
        assert staff.get(f"/api/v1/projects/{project.id}/payment").status_code == 403

    def test_view_level_reads_but_cannot_edit(self, admin_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{staff_user.id}",
            json={"rates_level": "view"},
        )
        staff = _login_as("staff")
        assert staff.get(f"/api/v1/projects/{project.id}/rates").status_code == 200
        r = staff.put(
            f"/api/v1/projects/{project.id}/rates",
            json={"rates": [{"item_kind": "door", "type_code": "D1", "price_paise": 1000}]},
        )
        assert r.status_code == 403

    def test_supervisor_cannot_grant_access(self, supervisor_client, staff_user, project, db_session):
        _assign(db_session, project, staff_user)
        r = supervisor_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{staff_user.id}",
            json={"rates_level": "edit"},
        )
        assert r.status_code == 403

    def test_site_staff_cannot_grant_their_own_access(
        self, staff_client, staff_user, project, db_session
    ):
        _assign(db_session, project, staff_user)
        r = staff_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{staff_user.id}",
            json={"rates_level": "edit"},
        )
        assert r.status_code == 403

    def test_send_to_production_defaults_on_when_assigned_via_the_api(
        self, admin_client, staff_user, project, flat, db_session
    ):
        """set_staff (the normal assignment path) creates a grant row with
        can_send_to_production explicitly on — unlike the raw ORM append
        used in TestUngrantedSiteStaff, which deliberately skips it."""
        r = admin_client.put(
            f"/api/v1/projects/{project.id}/staff", json={"user_ids": [staff_user.id]}
        )
        assert r.status_code == 200, r.text

        staff = _login_as("staff")
        r = staff.put(f"/api/v1/flats/{flat.id}/send-to-production")
        assert r.status_code == 200, r.text

    def test_admin_can_revoke_a_grant(
        self, admin_client, staff_user, project, flat, db_session
    ):
        admin_client.put(
            f"/api/v1/projects/{project.id}/staff", json={"user_ids": [staff_user.id]}
        )
        staff = _login_as("staff")
        assert staff.put(f"/api/v1/flats/{flat.id}/send-to-production").status_code == 200

        r = admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{staff_user.id}",
            json={"can_send_to_production": False},
        )
        assert r.status_code == 200, r.text
        assert staff.put(f"/api/v1/flats/{flat.id}/send-to-production").status_code == 403


class TestRolesAlwaysPass:
    def test_admin_needs_no_grant(self, admin_client, project):
        assert admin_client.get(f"/api/v1/projects/{project.id}/rates").status_code == 200
        body = admin_client.get(f"/api/v1/projects/{project.id}/my-access").json()
        assert all(body.values())

    def test_supervisor_needs_no_grant(self, supervisor_client, project):
        assert supervisor_client.get(f"/api/v1/projects/{project.id}/payment").status_code == 200
        body = supervisor_client.get(f"/api/v1/projects/{project.id}/my-access").json()
        assert all(body.values())


class TestRoleDefaultsMatchHistoricalBehavior:
    """The safety net for this feature: before any admin override exists,
    every role's effective access must reproduce exactly what it could do
    before per-project overrides were generalized to every role."""

    def test_supervisor_defaults_to_edit_everywhere(self, supervisor_client, project):
        body = supervisor_client.get(f"/api/v1/projects/{project.id}/my-access").json()
        levels = {k: v for k, v in body.items() if k.endswith("_level")}
        assert all(v == "edit" for v in levels.values())
        assert supervisor_client.get(f"/api/v1/projects/{project.id}/rates").status_code == 200
        assert supervisor_client.put(
            f"/api/v1/projects/{project.id}/rates",
            json={"rates": [{"item_kind": "door", "type_code": "D1", "price_paise": 1000}]},
        ).status_code == 200

    def test_store_defaults_to_edit_store_only(self, client, db_session, project):
        from app.domain.enums import Role
        from tests.conftest import _make_user

        _make_user(db_session, "storeuser", Role.STORE)
        c = _login_as("storeuser")
        body = c.get(f"/api/v1/projects/{project.id}/my-access").json()
        assert body["store_level"] == "edit"
        assert body["rates_level"] == "none"
        assert body["payment_level"] == "none"
        assert c.get(f"/api/v1/projects/{project.id}/rates").status_code == 403

    def test_accounts_defaults_to_edit_payment_only(self, client, db_session, project):
        from app.domain.enums import Role
        from tests.conftest import _make_user

        _make_user(db_session, "accountsuser", Role.ACCOUNTS)
        c = _login_as("accountsuser")
        body = c.get(f"/api/v1/projects/{project.id}/my-access").json()
        assert body["payment_level"] == "edit"
        assert body["store_level"] == "none"
        assert c.get(f"/api/v1/projects/{project.id}/payment").status_code == 200


class TestAdminOverridesBackOfficeRoles:
    """The concrete new capability: admin can restrict or expand a
    supervisor/store/accounts user's access on one specific project,
    without touching their access anywhere else."""

    def test_admin_dials_a_supervisor_down_to_view_only_on_one_project(
        self, admin_client, supervisor_user, project, db_session
    ):
        other = Project(name="Other Tower")
        db_session.add(other)
        db_session.commit()

        r = admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{supervisor_user.id}",
            json={"rates_level": "view"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["role"] == "supervisor"

        rate_payload = {"rates": [{"item_kind": "door", "type_code": "D1", "price_paise": 1000}]}
        supervisor = _login_as("supervisor")
        assert supervisor.get(f"/api/v1/projects/{project.id}/rates").status_code == 200
        assert supervisor.put(
            f"/api/v1/projects/{project.id}/rates", json=rate_payload
        ).status_code == 403
        # Untouched on the other project — the override is project-scoped.
        assert supervisor.put(
            f"/api/v1/projects/{other.id}/rates", json=rate_payload
        ).status_code == 200

    def test_admin_restricts_store_role_reviewing_a_material_request(
        self, admin_client, project, db_session
    ):
        from app.domain.enums import Role, StoreItemKind
        from app.models import StoreItem
        from tests.conftest import _make_user

        store_user = _make_user(db_session, "storeuser2", Role.STORE)
        item = StoreItem(project_id=project.id, name="Hinges", kind=StoreItemKind.MATERIAL.value)
        db_session.add(item)
        db_session.commit()

        admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{store_user.id}",
            json={"store_level": "view"},
        )
        store = _login_as("storeuser2")
        r = store.post(
            f"/api/v1/projects/{project.id}/store/dispatches",
            json={"lines": [{"store_item_id": item.id, "quantity": 1}]},
        )
        assert r.status_code == 403


class TestStaffAccessRoster:
    def test_admin_sees_assigned_staff_with_role_and_defaults(
        self, admin_client, staff_user, project, db_session
    ):
        admin_client.put(
            f"/api/v1/projects/{project.id}/staff", json={"user_ids": [staff_user.id]}
        )
        rows = admin_client.get(f"/api/v1/projects/{project.id}/staff-access").json()["rows"]
        assert len(rows) == 1
        assert rows[0]["user"]["username"] == "staff"
        assert rows[0]["role"] == "site_staff"
        assert rows[0]["access"]["can_send_to_production"] is True
        assert rows[0]["access"]["rates_level"] == "none"

    def test_back_office_roles_are_not_listed_until_overridden(
        self, admin_client, supervisor_user, project
    ):
        """Only project-relevant people show up: assigned site-staff (always
        have a row), plus anyone an admin has actually granted an exception
        to. A supervisor with no override just runs on the role default
        silently and isn't cluttering this list."""
        roster = admin_client.get(f"/api/v1/projects/{project.id}/staff-access").json()
        assert "supervisor" not in {r["user"]["username"] for r in roster["rows"]}
        assert "supervisor" in {c["user"]["username"] for c in roster["candidates"]}

        admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{supervisor_user.id}",
            json={"rates_level": "view"},
        )
        roster = admin_client.get(f"/api/v1/projects/{project.id}/staff-access").json()
        assert "supervisor" in {r["user"]["username"] for r in roster["rows"]}
        assert "supervisor" not in {c["user"]["username"] for c in roster["candidates"]}

    def test_removing_an_override_drops_it_from_the_roster(
        self, admin_client, supervisor_user, project
    ):
        admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{supervisor_user.id}",
            json={"rates_level": "view"},
        )
        r = admin_client.delete(
            f"/api/v1/projects/{project.id}/staff-access/{supervisor_user.id}"
        )
        assert r.status_code == 204
        rows = admin_client.get(f"/api/v1/projects/{project.id}/staff-access").json()["rows"]
        assert "supervisor" not in {r["user"]["username"] for r in rows}

    def test_supervisor_cannot_view_staff_access_roster(self, supervisor_client, project):
        r = supervisor_client.get(f"/api/v1/projects/{project.id}/staff-access")
        assert r.status_code == 403

    def test_unassigning_removes_the_grant_row(
        self, admin_client, staff_user, project, db_session
    ):
        admin_client.put(
            f"/api/v1/projects/{project.id}/staff", json={"user_ids": [staff_user.id]}
        )
        admin_client.put(f"/api/v1/projects/{project.id}/staff", json={"user_ids": []})
        rows = admin_client.get(f"/api/v1/projects/{project.id}/staff-access").json()["rows"]
        assert rows == []

    def test_cannot_override_an_admin(self, admin_client, admin_user, project):
        r = admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{admin_user.id}",
            json={"rates_level": "none"},
        )
        assert r.status_code == 404


class TestDeleteProject:
    def test_admin_can_delete(self, admin_client, project, db_session):
        r = admin_client.delete(f"/api/v1/projects/{project.id}")
        assert r.status_code == 204
        assert db_session.get(Project, project.id) is None

    def test_supervisor_cannot_delete(self, supervisor_client, project):
        r = supervisor_client.delete(f"/api/v1/projects/{project.id}")
        assert r.status_code == 403

    def test_site_staff_cannot_delete(self, staff_client, project):
        r = staff_client.delete(f"/api/v1/projects/{project.id}")
        assert r.status_code == 403

    def test_deleting_a_project_cascades_its_floors_and_flats(
        self, admin_client, project, flat, db_session
    ):
        floor_id = flat.floor_id
        r = admin_client.delete(f"/api/v1/projects/{project.id}")
        assert r.status_code == 204
        assert db_session.get(Flat, flat.id) is None
        assert db_session.get(Floor, floor_id) is None
