"""Project contacts and the door/frame order specification card."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import Project
from app.schemas.project import ContactInput
from app.schemas.specification import DoorSpecInput, FrameSpecInput
from app.services import project_service, specification_service
from tests.conftest import PASSWORD


def _login_as(username: str) -> TestClient:
    """A second, independently-authenticated client — see test_project_access's
    _login_as for why admin_client/staff_client can't be used together."""
    from app.api.auth_deps import CSRF_COOKIE, CSRF_HEADER

    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    c.headers[CSRF_HEADER] = c.cookies.get(CSRF_COOKIE)
    return c


@pytest.fixture
def project(db_session) -> Project:
    p = Project(name="Spec Tower", customer_name="Acme")
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


class TestContacts:
    def test_update_replaces_the_full_list(self, db_session, project):
        contacts = project_service.update_contacts(
            db_session,
            project,
            [ContactInput(name="Site Supervisor", phone="9000000001")],
        )
        assert [(c.name, c.phone) for c in contacts] == [("Site Supervisor", "9000000001")]

        contacts = project_service.update_contacts(
            db_session,
            project,
            [
                ContactInput(name="Watchman", phone="9000000002"),
                ContactInput(name="Owner", phone="9000000003"),
            ],
        )
        assert [c.name for c in contacts] == ["Watchman", "Owner"]

    def test_empty_list_clears_contacts(self, db_session, project):
        project_service.update_contacts(
            db_session, project, [ContactInput(name="A", phone="1")]
        )
        contacts = project_service.update_contacts(db_session, project, [])
        assert contacts == []


class TestSpecificationCard:
    def test_read_starts_empty(self, db_session, project):
        card = specification_service.read_card(db_session, project.id)
        assert card.door_specs == []
        assert card.frame_specs == []

    def test_update_adds_a_door_and_a_frame(self, db_session, project):
        card = specification_service.update_card(
            db_session,
            project.id,
            [DoorSpecInput(label="Main Door", wood="Hard Wood (HW)", grade="BWP", total_qty=12)],
            [FrameSpecInput(label="Frame", frame_style="Standard")],
        )
        assert len(card.door_specs) == 1
        main = card.door_specs[0]
        assert main.label == "Main Door"
        assert main.wood == "Hard Wood (HW)"
        assert main.grade == "BWP"
        assert main.total_qty == 12
        assert len(card.frame_specs) == 1
        assert card.frame_specs[0].label == "Frame"
        assert card.frame_specs[0].frame_style == "Standard"

    def test_update_is_idempotent_upsert_by_id(self, db_session, project):
        card = specification_service.update_card(
            db_session, project.id, [DoorSpecInput(label="Bath Door", wood="MR")], []
        )
        door_id = card.door_specs[0].id
        card = specification_service.update_card(
            db_session,
            project.id,
            [DoorSpecInput(id=door_id, label="Bath Door", wood="BWR")],
            [],
        )
        assert len(card.door_specs) == 1
        assert card.door_specs[0].wood == "BWR"

    def test_update_can_add_multiple_and_remove(self, db_session, project):
        card = specification_service.update_card(
            db_session,
            project.id,
            [DoorSpecInput(label="Main Door"), DoorSpecInput(label="Study Door")],
            [],
        )
        assert [d.label for d in card.door_specs] == ["Main Door", "Study Door"]
        keep = card.door_specs[0]
        card = specification_service.update_card(
            db_session,
            project.id,
            [DoorSpecInput(id=keep.id, label=keep.label)],
            [],
        )
        assert [d.label for d in card.door_specs] == ["Main Door"]

    def test_empty_lists_clear_everything(self, db_session, project):
        specification_service.update_card(
            db_session, project.id, [DoorSpecInput(label="Main Door")], [FrameSpecInput(label="Frame")]
        )
        card = specification_service.update_card(db_session, project.id, [], [])
        assert card.door_specs == []
        assert card.frame_specs == []


class TestSpecificationAccess:
    """GET stays open to any project reader; PUT needs can_manage_specifications
    (admin/supervisor always pass by role)."""

    def test_site_staff_without_grant_can_read_but_not_write(
        self, staff_client, staff_user, project, db_session
    ):
        project.staff.append(staff_user)
        db_session.commit()

        r = staff_client.get(f"/api/v1/projects/{project.id}/specifications")
        assert r.status_code == 200

        r = staff_client.put(
            f"/api/v1/projects/{project.id}/specifications",
            json={"door_specs": [], "frame_specs": []},
        )
        assert r.status_code == 403

    def test_admin_grant_opens_write_access(
        self, admin_client, staff_user, project, db_session
    ):
        project.staff.append(staff_user)
        db_session.commit()
        staff = _login_as("staff")
        assert staff.put(
            f"/api/v1/projects/{project.id}/specifications",
            json={"door_specs": [], "frame_specs": []},
        ).status_code == 403

        r = admin_client.patch(
            f"/api/v1/projects/{project.id}/staff-access/{staff_user.id}",
            json={"specifications_level": "edit"},
        )
        assert r.status_code == 200, r.text

        r = staff.put(
            f"/api/v1/projects/{project.id}/specifications",
            json={"door_specs": [{"label": "Main Door", "wood": "Pine"}], "frame_specs": []},
        )
        assert r.status_code == 200, r.text
        main = next(d for d in r.json()["door_specs"] if d["label"] == "Main Door")
        assert main["wood"] == "Pine"

    def test_admin_needs_no_grant(self, admin_client, project):
        r = admin_client.put(
            f"/api/v1/projects/{project.id}/specifications",
            json={"door_specs": [], "frame_specs": []},
        )
        assert r.status_code == 200
