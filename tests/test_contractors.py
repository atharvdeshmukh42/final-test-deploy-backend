import pytest

from app.models import Door, Flat, Floor, Frame, Project

PASSWORD = "correct-horse-battery-staple"


@pytest.fixture
def project_with_items(db_session) -> Project:
    """A project with one door at 80% and one frame at 30% installation progress."""
    project = Project(name="Tower", customer_name="Acme")
    db_session.add(project)
    db_session.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db_session.add(floor)
    db_session.flush()
    flat = Flat(floor_id=floor.id, flat_number="101")
    db_session.add(flat)
    db_session.flush()
    db_session.add_all(
        [
            Door(
                flat_id=flat.id,
                door_type="MD",
                phase="Installation",
                door_fitting=True,
                screw_hardware=True,
                lock_fitting=True,
                other_hardware=True,
            ),  # 35+15+15+15 = 80%
            Frame(flat_id=flat.id, frame_type="GT", phase="Installation", jam_1st=True),  # 30%
        ]
    )
    db_session.commit()
    return project


def _make_contractor(client, **overrides):
    body = {"name": "Ravi Installs", "company": "Ravi & Co", **overrides}
    r = client.post("/api/v1/contractors", json=body)
    assert r.status_code == 201, r.text
    return r.json()


class TestPermissions:
    def test_site_staff_cannot_list_contractors(self, staff_client):
        assert staff_client.get("/api/v1/contractors").status_code == 403

    def test_site_staff_cannot_create_contractor(self, staff_client):
        assert staff_client.post("/api/v1/contractors", json={"name": "X"}).status_code == 403

    def test_site_staff_cannot_see_project_payout(self, staff_client, project_with_items):
        assert staff_client.get(f"/api/v1/projects/{project_with_items.id}/payout").status_code == 403

    def test_site_staff_cannot_see_project_rates(self, staff_client, project_with_items):
        assert staff_client.get(f"/api/v1/projects/{project_with_items.id}/rates").status_code == 403

    def test_site_staff_can_see_assigned_project_summary(
        self, staff_client, staff_user, project_with_items, db_session
    ):
        # Summary is operational data (counts/progress), no money — visible to
        # the site staff assigned to that project.
        project_with_items.staff.append(staff_user)
        db_session.commit()
        r = staff_client.get(f"/api/v1/projects/{project_with_items.id}/summary")
        assert r.status_code == 200

    def test_site_staff_cannot_see_unassigned_project_summary(
        self, staff_client, project_with_items
    ):
        # Not assigned → hidden as if it doesn't exist, so ids can't be probed.
        r = staff_client.get(f"/api/v1/projects/{project_with_items.id}/summary")
        assert r.status_code == 404

    def test_supervisor_can_list_contractors(self, supervisor_client):
        assert supervisor_client.get("/api/v1/contractors").status_code == 200


class TestContractorCrud:
    def test_create_and_read_full(self, supervisor_client):
        created = _make_contractor(
            supervisor_client,
            aadhaar_number="1234 5678 9012",
            pan_number="abcde1234f",
            gst_number="22ABCDE1234F1Z5",
        )
        detail = supervisor_client.get(f"/api/v1/contractors/{created['id']}").json()
        assert detail["aadhaar_number"] == "123456789012"  # normalised, unmasked in detail
        assert detail["pan_number"] == "ABCDE1234F"  # upper-cased

    def test_invalid_pan_is_rejected(self, supervisor_client):
        r = supervisor_client.post(
            "/api/v1/contractors", json={"name": "X", "pan_number": "NOTAPAN"}
        )
        assert r.status_code == 422

    def test_invalid_aadhaar_is_rejected(self, supervisor_client):
        r = supervisor_client.post(
            "/api/v1/contractors", json={"name": "X", "aadhaar_number": "123"}
        )
        assert r.status_code == 422

    def test_list_masks_kyc(self, supervisor_client):
        _make_contractor(supervisor_client, aadhaar_number="123456789012")
        row = next(
            c for c in supervisor_client.get("/api/v1/contractors").json()["items"]
            if c["aadhaar_number"]
        )
        assert row["aadhaar_number"].endswith("9012")
        assert row["aadhaar_number"].startswith("•")
        assert "12345678" not in row["aadhaar_number"]

    def test_update_edits_fields(self, supervisor_client):
        created = _make_contractor(supervisor_client)
        r = supervisor_client.patch(
            f"/api/v1/contractors/{created['id']}", json={"phone": "9876543210"}
        )
        assert r.status_code == 200
        assert r.json()["phone"] == "9876543210"

    def test_name_cannot_be_blanked(self, supervisor_client):
        created = _make_contractor(supervisor_client)
        r = supervisor_client.patch(f"/api/v1/contractors/{created['id']}", json={"name": "  "})
        assert r.status_code == 422


class TestAssignmentAndDelete:
    def test_assign_shows_on_project(self, supervisor_client, project_with_items):
        c = _make_contractor(supervisor_client)
        pid = project_with_items.id
        r = supervisor_client.put(f"/api/v1/projects/{pid}/contractor", json={"contractor_id": c["id"]})
        assert r.status_code == 200
        assert r.json()["contractor"]["name"] == "Ravi Installs"

    def test_delete_blocked_while_assigned(self, supervisor_client, project_with_items):
        c = _make_contractor(supervisor_client)
        pid = project_with_items.id
        supervisor_client.put(f"/api/v1/projects/{pid}/contractor", json={"contractor_id": c["id"]})
        assert supervisor_client.delete(f"/api/v1/contractors/{c['id']}").status_code == 409

    def test_delete_allowed_after_unassign(self, supervisor_client, project_with_items):
        c = _make_contractor(supervisor_client)
        pid = project_with_items.id
        supervisor_client.put(f"/api/v1/projects/{pid}/contractor", json={"contractor_id": c["id"]})
        supervisor_client.put(f"/api/v1/projects/{pid}/contractor", json={"contractor_id": None})
        assert supervisor_client.delete(f"/api/v1/contractors/{c['id']}").status_code == 204


class TestRatesAndPayout:
    def test_rate_card_lists_only_the_projects_types(self, supervisor_client, project_with_items):
        card = supervisor_client.get(f"/api/v1/projects/{project_with_items.id}/rates").json()
        assert all(r["price_paise"] is None for r in card["rates"])
        # Only the types this project actually contains: one door (MD), one frame (GT).
        assert {(r["item_kind"], r["type_code"]) for r in card["rates"]} == {
            ("door", "MD"),
            ("frame", "GT"),
        }

    def test_any_type_code_accepted(self, supervisor_client, project_with_items):
        # Types are open per project, so a code outside the catalog is accepted, not
        # rejected — otherwise a project's real type could never be priced.
        pid = project_with_items.id
        r = supervisor_client.put(
            f"/api/v1/projects/{pid}/rates",
            json={"rates": [{"item_kind": "door", "type_code": "MB2", "price_paise": 100}]},
        )
        assert r.status_code == 200, r.text
        priced = next(x for x in r.json()["rates"] if x["type_code"] == "MB2")
        assert priced["price_paise"] == 100

    def test_payout_is_pro_rata(self, supervisor_client, project_with_items):
        pid = project_with_items.id
        supervisor_client.put(
            f"/api/v1/projects/{pid}/rates",
            json={
                "rates": [
                    {"item_kind": "door", "type_code": "MD", "price_paise": 100_000},
                    {"item_kind": "frame", "type_code": "GT", "price_paise": 50_000},
                ]
            },
        )
        payout = supervisor_client.get(f"/api/v1/projects/{pid}/payout").json()
        # door 80% of ₹1000 = ₹800 ; frame 30% of ₹500 = ₹150 ; total ₹950
        assert payout["total_paise"] == 80_000 + 15_000
        assert payout["unrated"] == []

    def test_unrated_type_surfaced(self, supervisor_client, project_with_items):
        pid = project_with_items.id
        supervisor_client.put(
            f"/api/v1/projects/{pid}/rates",
            json={"rates": [{"item_kind": "door", "type_code": "MD", "price_paise": 100_000}]},
        )
        payout = supervisor_client.get(f"/api/v1/projects/{pid}/payout").json()
        # frame GT has progress but no rate; the door MD is priced and not flagged.
        assert payout["unrated"] == [{"item_kind": "frame", "type_code": "GT"}]

    def test_contractor_payout_rolls_up_projects(self, supervisor_client, project_with_items):
        pid = project_with_items.id
        supervisor_client.put(
            f"/api/v1/projects/{pid}/rates",
            json={"rates": [{"item_kind": "door", "type_code": "MD", "price_paise": 100_000}]},
        )
        c = _make_contractor(supervisor_client)
        supervisor_client.put(f"/api/v1/projects/{pid}/contractor", json={"contractor_id": c["id"]})

        payout = supervisor_client.get(f"/api/v1/contractors/{c['id']}/payout").json()
        assert payout["total_paise"] == 80_000  # only the door is priced
        assert payout["projects"][0]["project_id"] == pid

        listed = next(
            row for row in supervisor_client.get("/api/v1/contractors").json()["items"]
            if row["id"] == c["id"]
        )
        assert listed["payout_total_paise"] == 80_000
        assert listed["project_count"] == 1

    def test_clearing_a_rate_removes_it(self, supervisor_client, project_with_items):
        pid = project_with_items.id
        supervisor_client.put(
            f"/api/v1/projects/{pid}/rates",
            json={"rates": [{"item_kind": "door", "type_code": "MD", "price_paise": 100_000}]},
        )
        supervisor_client.put(
            f"/api/v1/projects/{pid}/rates",
            json={"rates": [{"item_kind": "door", "type_code": "MD", "price_paise": None}]},
        )
        payout = supervisor_client.get(f"/api/v1/projects/{pid}/payout").json()
        assert payout["total_paise"] == 0
