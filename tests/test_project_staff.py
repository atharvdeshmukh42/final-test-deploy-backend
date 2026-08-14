"""Assigning site staff to projects, and the visibility that follows from it.

Site staff see only the projects they're assigned to. Admins and supervisors
alike may assign any site-staff member to a project.
"""

import pytest

from app.core.security import hash_password
from app.domain.enums import Role
from app.models import Project, User

PASSWORD = "correct-horse-battery-staple"


def _staff(db_session, username, manager_id=None):
    user = User(
        username=username,
        email=f"{username}@example.test",
        role=Role.SITE_STAFF,
        manager_id=manager_id,
        hashed_password=hash_password(PASSWORD),
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def project(db_session) -> Project:
    p = Project(name="Tower", customer_name="Acme")
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


class TestAssignment:
    def test_admin_assigns_site_staff(self, admin_client, project, db_session):
        anil = _staff(db_session, "anil")
        r = admin_client.put(
            f"/api/v1/projects/{project.id}/staff", json={"user_ids": [anil.id]}
        )
        assert r.status_code == 200, r.text
        assigned = {u["username"] for u in r.json()["assigned"]}
        assert assigned == {"anil"}

    def test_staff_endpoint_lists_available(self, admin_client, project, db_session):
        _staff(db_session, "anil")
        _staff(db_session, "deepak")
        available = admin_client.get(f"/api/v1/projects/{project.id}/staff").json()["available"]
        assert {u["username"] for u in available} == {"anil", "deepak"}

    def test_site_staff_cannot_assign(self, staff_client, project, db_session):
        anil = _staff(db_session, "anil")
        r = staff_client.put(
            f"/api/v1/projects/{project.id}/staff", json={"user_ids": [anil.id]}
        )
        assert r.status_code == 403

    def test_supervisor_sees_all_site_staff_as_available(
        self, supervisor_client, supervisor_user, project, db_session
    ):
        _staff(db_session, "mine", manager_id=supervisor_user.id)
        _staff(db_session, "theirs")  # appointed by someone else
        available = supervisor_client.get(
            f"/api/v1/projects/{project.id}/staff"
        ).json()["available"]
        assert {u["username"] for u in available} == {"mine", "theirs"}

    def test_supervisor_can_assign_any_site_staff(
        self, supervisor_client, project, db_session
    ):
        outsider = _staff(db_session, "outsider")
        r = supervisor_client.put(
            f"/api/v1/projects/{project.id}/staff", json={"user_ids": [outsider.id]}
        )
        assert r.status_code == 200, r.text
        assert {u["username"] for u in r.json()["assigned"]} == {"outsider"}


class TestVisibility:
    def test_site_staff_list_only_assigned_projects(
        self, client, db_session
    ):
        from app.api.auth_deps import CSRF_COOKIE, CSRF_HEADER

        assigned = Project(name="Assigned")
        hidden = Project(name="Hidden")
        db_session.add_all([assigned, hidden])
        db_session.commit()

        worker = _staff(db_session, "worker")
        assigned.staff.append(worker)
        db_session.commit()

        r = client.post("/api/v1/auth/login", json={"username": "worker", "password": PASSWORD})
        assert r.status_code == 200
        client.headers[CSRF_HEADER] = client.cookies.get(CSRF_COOKIE)

        names = {p["name"] for p in client.get("/api/v1/projects").json()["items"]}
        assert names == {"Assigned"}

    def test_admin_lists_every_project(self, admin_client, db_session):
        db_session.add_all([Project(name="A"), Project(name="B")])
        db_session.commit()
        names = {p["name"] for p in admin_client.get("/api/v1/projects").json()["items"]}
        assert {"A", "B"} <= names
