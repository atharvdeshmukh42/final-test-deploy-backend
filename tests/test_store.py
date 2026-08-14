"""Store dispatch and the dispatch-return flow (bringing back wrongly-sent or
over-sent material without touching the original dispatch record)."""

import pytest
from fastapi.testclient import TestClient

from app.domain.enums import StoreItemKind
from app.main import app
from app.models import Door, Flat, Floor, Project, StoreItem
from tests.conftest import PASSWORD


def _login_as(username: str) -> TestClient:
    """A second, independently-authenticated client — admin_client and
    staff_client share one TestClient/cookie-jar, so a test needing both
    roles at once needs its own extra client (see test_project_access)."""
    from app.api.auth_deps import CSRF_COOKIE, CSRF_HEADER

    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    c.headers[CSRF_HEADER] = c.cookies.get(CSRF_COOKIE)
    return c


@pytest.fixture
def project(db_session) -> Project:
    p = Project(name="Store Tower", customer_name="Acme")
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


@pytest.fixture
def item(db_session, project) -> StoreItem:
    i = StoreItem(project_id=project.id, name="Hinges", kind=StoreItemKind.MATERIAL.value)
    db_session.add(i)
    db_session.commit()
    db_session.refresh(i)
    return i


def _dispatch(admin_client, project_id, item_id, quantity):
    r = admin_client.post(
        f"/api/v1/projects/{project_id}/store/dispatches",
        json={"lines": [{"store_item_id": item_id, "quantity": quantity}]},
    )
    assert r.status_code == 201, r.text
    return r.json()


class TestDispatchReturn:
    def test_partial_return_reduces_outstanding(self, admin_client, project, item):
        dispatch = _dispatch(admin_client, project.id, item.id, 5)
        line = dispatch["lines"][0]
        assert line["returned_quantity"] == 0

        r = admin_client.post(
            f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/{line['id']}/return",
            json={"quantity": 3, "note": "Wrong size sent"},
        )
        assert r.status_code == 200, r.text
        updated_line = r.json()["lines"][0]
        assert updated_line["quantity"] == 5
        assert updated_line["returned_quantity"] == 3

    def test_returns_accumulate_across_calls(self, admin_client, project, item):
        dispatch = _dispatch(admin_client, project.id, item.id, 5)
        line_id = dispatch["lines"][0]["id"]

        for qty in (2, 1):
            r = admin_client.post(
                f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/{line_id}/return",
                json={"quantity": qty},
            )
            assert r.status_code == 200, r.text
        assert r.json()["lines"][0]["returned_quantity"] == 3

    def test_cannot_return_more_than_still_outstanding(self, admin_client, project, item):
        dispatch = _dispatch(admin_client, project.id, item.id, 5)
        line_id = dispatch["lines"][0]["id"]

        r = admin_client.post(
            f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/{line_id}/return",
            json={"quantity": 4},
        )
        assert r.status_code == 200, r.text

        r = admin_client.post(
            f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/{line_id}/return",
            json={"quantity": 2},  # only 1 left outstanding
        )
        assert r.status_code == 409, r.text

    def test_returning_all_of_it_is_allowed(self, admin_client, project, item):
        dispatch = _dispatch(admin_client, project.id, item.id, 5)
        line_id = dispatch["lines"][0]["id"]

        r = admin_client.post(
            f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/{line_id}/return",
            json={"quantity": 5},
        )
        assert r.status_code == 200, r.text
        assert r.json()["lines"][0]["returned_quantity"] == 5

    def test_unknown_line_is_404(self, admin_client, project, item):
        dispatch = _dispatch(admin_client, project.id, item.id, 5)
        r = admin_client.post(
            f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/999999/return",
            json={"quantity": 1},
        )
        assert r.status_code == 404

    def test_site_staff_without_grant_is_forbidden(
        self, admin_client, staff_user, project, item, db_session
    ):
        project.staff.append(staff_user)
        db_session.commit()
        dispatch = _dispatch(admin_client, project.id, item.id, 5)
        line_id = dispatch["lines"][0]["id"]

        staff = _login_as("staff")
        r = staff.post(
            f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/{line_id}/return",
            json={"quantity": 1},
        )
        assert r.status_code == 403

    def test_stock_summary_reflects_the_return(self, admin_client, project, item):
        dispatch = _dispatch(admin_client, project.id, item.id, 10)
        line_id = dispatch["lines"][0]["id"]
        admin_client.post(
            f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/{line_id}/return",
            json={"quantity": 4},
        )

        r = admin_client.get(f"/api/v1/projects/{project.id}/store/summary")
        assert r.status_code == 200, r.text
        row = next(s for s in r.json()["stock"] if s["store_item_id"] == item.id)
        assert row["dispatched_qty"] == 6

    def test_return_appears_in_the_transaction_feed(self, admin_client, project, item):
        dispatch = _dispatch(admin_client, project.id, item.id, 5)
        line_id = dispatch["lines"][0]["id"]
        admin_client.post(
            f"/api/v1/projects/{project.id}/store/dispatches/{dispatch['id']}/lines/{line_id}/return",
            json={"quantity": 2, "note": "extra sent by mistake"},
        )

        r = admin_client.get(f"/api/v1/projects/{project.id}/transactions")
        assert r.status_code == 200, r.text
        entries = r.json()["entries"]
        returned = next(e for e in entries if e["kind"] == "return")
        assert "2× Hinges" in returned["detail"]
        assert "extra sent by mistake" in returned["detail"]


class TestMaterialRequirement:
    """The whole-project requirement (every door/frame, any status) is a
    different number from stock_summary's installed-only estimate — this is
    the behavior that actually justifies the two separate endpoints."""

    def test_requirement_counts_every_door_not_just_installed(
        self, admin_client, db_session, project, item
    ):
        floor = Floor(project_id=project.id, floor_number="1")
        db_session.add(floor)
        db_session.flush()
        flat = Flat(floor_id=floor.id, flat_number="101")
        db_session.add(flat)
        db_session.flush()
        db_session.add_all([
            Door(flat_id=flat.id, door_type="MD", status="Pending"),
            Door(flat_id=flat.id, door_type="MD", status="Installed"),
            Door(flat_id=flat.id, door_type="MD", status="Checked & Done"),
        ])
        db_session.commit()

        r = admin_client.put(
            f"/api/v1/projects/{project.id}/store/utilization",
            json={"lines": [{
                "item_kind": "door", "type_code": "MD",
                "store_item_id": item.id, "qty_per_unit": 2,
            }]},
        )
        assert r.status_code == 200, r.text

        _dispatch(admin_client, project.id, item.id, 4)

        req = admin_client.get(f"/api/v1/projects/{project.id}/store/requirement")
        assert req.status_code == 200, req.text
        rows = req.json()["rows"]
        assert len(rows) == 1
        row = rows[0]
        assert row["required_qty"] == 6  # 3 doors x 2 per unit, regardless of status
        assert row["dispatched_qty"] == 4
        assert row["pending_qty"] == 2

        # stock_summary's installed-only estimate only counts 2 of the 3 doors.
        summary = admin_client.get(f"/api/v1/projects/{project.id}/store/summary")
        assert summary.status_code == 200, summary.text
        stock_row = next(s for s in summary.json()["stock"] if s["store_item_id"] == item.id)
        assert stock_row["estimated_used_qty"] == 4  # 2 installed doors x 2 per unit
        assert stock_row["remaining_qty"] == 0

    def test_requirement_only_includes_tracked_material(self, admin_client, project, db_session):
        consumable = StoreItem(
            project_id=project.id, name="Fevicol", kind=StoreItemKind.CONSUMABLE.value
        )
        db_session.add(consumable)
        db_session.commit()
        db_session.refresh(consumable)
        _dispatch(admin_client, project.id, consumable.id, 10)

        r = admin_client.get(f"/api/v1/projects/{project.id}/store/requirement")
        assert r.status_code == 200, r.text
        assert r.json()["rows"] == []
