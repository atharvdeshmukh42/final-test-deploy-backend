"""Project expenses: a site-staff spend request (amount, reason, date),
verified by an admin/supervisor via accept/reject."""

import pytest
from fastapi.testclient import TestClient

from app.api.auth_deps import CSRF_COOKIE, CSRF_HEADER
from app.main import app
from app.models import Project

PASSWORD = "correct-horse-battery-staple"


@pytest.fixture
def project(db_session) -> Project:
    p = Project(name="Tower", customer_name="Acme")
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


def _assign(admin_client, project_id, user_id):
    r = admin_client.put(
        f"/api/v1/projects/{project_id}/staff", json={"user_ids": [user_id]}
    )
    assert r.status_code == 200, r.text


def _login_as(username: str) -> TestClient:
    """A second, independently-cookied client for a test that needs two
    signed-in actors at once — admin_client/staff_client share one cookie
    jar (see conftest's `client` fixture), so signing in on both in the
    same test would silently clobber the first session."""
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    c.headers[CSRF_HEADER] = c.cookies.get(CSRF_COOKIE)
    return c


class TestSubmission:
    def test_assigned_staff_can_submit(self, admin_client, staff_user, project):
        _assign(admin_client, project.id, staff_user.id)
        staff_client = _login_as("staff")
        r = staff_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 45000, "reason": "Auto-rickshaw fare", "spent_on": "2026-08-10"},
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["status"] == "pending"
        assert body["amount_paise"] == 45000
        assert body["reason"] == "Auto-rickshaw fare"
        assert body["requested_by_label"] == "staff"

    def test_unassigned_staff_is_hidden(self, staff_client, project):
        r = staff_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 1000, "reason": "Snacks"},
        )
        assert r.status_code == 404

    def test_defaults_spent_on_to_today(self, admin_client, project):
        r = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 1000, "reason": "Tea for the site team"},
        )
        assert r.status_code == 201, r.text
        assert r.json()["spent_on"] is not None

    def test_admin_and_supervisor_can_submit_without_assignment(
        self, admin_client, supervisor_client, project
    ):
        assert admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 2000, "reason": "Cement bags"},
        ).status_code == 201
        assert supervisor_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 3000, "reason": "Nails"},
        ).status_code == 201

    def test_zero_amount_is_rejected(self, admin_client, project):
        r = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 0, "reason": "Nothing"},
        )
        assert r.status_code == 422

    def test_blank_reason_is_rejected(self, admin_client, project):
        r = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 1000, "reason": ""},
        )
        assert r.status_code == 422


class TestListing:
    def test_assigned_staff_sees_project_expenses(
        self, admin_client, staff_user, project
    ):
        _assign(admin_client, project.id, staff_user.id)
        admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 5000, "reason": "Diesel"},
        )
        staff_client = _login_as("staff")
        rows = staff_client.get(f"/api/v1/projects/{project.id}/expenses").json()
        assert len(rows) == 1

    def test_unassigned_staff_cannot_list(self, staff_client, project):
        r = staff_client.get(f"/api/v1/projects/{project.id}/expenses")
        assert r.status_code == 404


class TestReview:
    def test_supervisor_accepts_pending_request(self, admin_client, supervisor_client, project):
        created = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 8000, "reason": "Site lunch"},
        ).json()
        r = supervisor_client.post(
            f"/api/v1/projects/{project.id}/expenses/{created['id']}/review",
            json={"decision": "accepted", "note": "Verified with receipt"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "accepted"
        assert body["reviewed_by_label"] == "supervisor"
        assert body["review_note"] == "Verified with receipt"
        assert body["reviewed_at"] is not None

    def test_admin_rejects_pending_request(self, admin_client, project):
        created = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 8000, "reason": "Unclear spend"},
        ).json()
        r = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses/{created['id']}/review",
            json={"decision": "rejected"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "rejected"

    def test_site_staff_cannot_review(self, admin_client, staff_user, project):
        _assign(admin_client, project.id, staff_user.id)
        created = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 8000, "reason": "Site lunch"},
        ).json()
        staff_client = _login_as("staff")
        r = staff_client.post(
            f"/api/v1/projects/{project.id}/expenses/{created['id']}/review",
            json={"decision": "accepted"},
        )
        assert r.status_code == 403

    def test_already_reviewed_cannot_be_reviewed_again(self, admin_client, project):
        created = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 8000, "reason": "Site lunch"},
        ).json()
        admin_client.post(
            f"/api/v1/projects/{project.id}/expenses/{created['id']}/review",
            json={"decision": "accepted"},
        )
        r = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses/{created['id']}/review",
            json={"decision": "rejected"},
        )
        assert r.status_code == 409


class TestDeletion:
    def test_admin_can_delete_any_expense(self, admin_client, project):
        created = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 1000, "reason": "Typo entry"},
        ).json()
        r = admin_client.delete(f"/api/v1/projects/{project.id}/expenses/{created['id']}")
        assert r.status_code == 204
        assert admin_client.get(f"/api/v1/projects/{project.id}/expenses").json() == []

    def test_staff_can_cancel_own_pending_request(
        self, admin_client, staff_user, project
    ):
        _assign(admin_client, project.id, staff_user.id)
        staff_client = _login_as("staff")
        created = staff_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 1000, "reason": "Mistaken entry"},
        ).json()
        r = staff_client.delete(f"/api/v1/projects/{project.id}/expenses/{created['id']}")
        assert r.status_code == 204

    def test_staff_cannot_delete_others_request(
        self, admin_client, staff_user, project
    ):
        _assign(admin_client, project.id, staff_user.id)
        created = admin_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 1000, "reason": "Not yours"},
        ).json()
        staff_client = _login_as("staff")
        r = staff_client.delete(f"/api/v1/projects/{project.id}/expenses/{created['id']}")
        assert r.status_code == 403

    def test_staff_cannot_delete_own_reviewed_request(
        self, admin_client, staff_user, project
    ):
        _assign(admin_client, project.id, staff_user.id)
        staff_client = _login_as("staff")
        created = staff_client.post(
            f"/api/v1/projects/{project.id}/expenses",
            json={"amount_paise": 1000, "reason": "Already approved"},
        ).json()
        admin_client.post(
            f"/api/v1/projects/{project.id}/expenses/{created['id']}/review",
            json={"decision": "accepted"},
        )
        r = staff_client.delete(f"/api/v1/projects/{project.id}/expenses/{created['id']}")
        assert r.status_code == 403
