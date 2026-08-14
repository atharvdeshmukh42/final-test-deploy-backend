"""A door/frame owed a replacement — damaged, wrong size, or fitted at the
wrong opening. Money is never touched: the checklist is never toggled by any
of this, only the item's stage and the replacement record's own state.
"""

from datetime import date

from app.models import Door, Flat, Floor, Frame, Project


def _project_with_two_doors(db) -> tuple[int, int, int, int]:
    """A flat with D1 (measured, dispatched, mid-fit) and D2 (never measured,
    never dispatched — its own door never arrived). Returns
    (project_id, flat_id, door_a_id, door_b_id)."""
    project = Project(name="Replacement Tower", customer_name="Acme")
    db.add(project)
    db.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number="402")
    db.add(flat)
    db.flush()
    door_a = Door(
        flat_id=flat.id, door_type="D1", height=2090, width=890,
        phase="Installation", status="In Progress",
        dispatched_on=date(2026, 8, 1), door_fitting=True,
    )
    door_b = Door(flat_id=flat.id, door_type="D2", phase="Measurement", status="Pending")
    db.add_all([door_a, door_b])
    db.commit()
    return project.id, flat.id, door_a.id, door_b.id


def _find_item(structure: dict, kind: str, item_id: int) -> dict:
    key = "doors" if kind == "door" else "frames"
    for floor in structure["floors"]:
        for flat in floor["flats"]:
            for row in flat[key]:
                if row["id"] == item_id:
                    return row
    raise AssertionError(f"{kind} {item_id} not found in structure")


class TestDirectDamage:
    def test_reporting_damage_marks_replacement_pending_and_stage(self, admin_client, db_session):
        pid, _, door_id, _ = _project_with_two_doors(db_session)
        r = admin_client.post(
            f"/api/v1/doors/{door_id}/replacements",
            json={"reason": "damaged_while_fitting", "note": "Bottom rail cracked"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["state"] == "reported"
        assert body["item_kind"] == "door"
        assert body["item_id"] == door_id

        structure = admin_client.get(f"/api/v1/projects/{pid}/structure").json()
        door = _find_item(structure, "door", door_id)
        assert door["stage"] == "needs_replacement"
        assert door["replacement_pending"] is True
        # Money is never touched: the earlier fitting tick survives.
        assert door["door_fitting"] is True

    def test_handover_is_blocked_while_pending(self, admin_client, db_session):
        _, _, door_id, _ = _project_with_two_doors(db_session)
        admin_client.post(f"/api/v1/doors/{door_id}/replacements", json={"reason": "wrong_size"})
        r = admin_client.put(
            f"/api/v1/doors/{door_id}/installation", json={"checking_handover": True}
        )
        assert r.status_code == 409

    def test_cannot_report_twice_while_open(self, admin_client, db_session):
        _, _, door_id, _ = _project_with_two_doors(db_session)
        admin_client.post(f"/api/v1/doors/{door_id}/replacements", json={"reason": "wrong_size"})
        r = admin_client.post(f"/api/v1/doors/{door_id}/replacements", json={"reason": "lost"})
        assert r.status_code == 409

    def test_cannot_report_against_an_unmeasured_item(self, admin_client, db_session):
        _, _, _, door_b = _project_with_two_doors(db_session)
        r = admin_client.post(
            f"/api/v1/doors/{door_b}/replacements", json={"reason": "wrong_size"}
        )
        assert r.status_code == 400


class TestReviewLifecycle:
    def test_reject_clears_pending_without_a_fix(self, admin_client, db_session):
        pid, _, door_id, _ = _project_with_two_doors(db_session)
        rep = admin_client.post(
            f"/api/v1/doors/{door_id}/replacements", json={"reason": "lost"}
        ).json()
        r = admin_client.post(
            f"/api/v1/projects/{pid}/replacements/{rep['id']}/review",
            json={"decision": False, "note": "Found it, false alarm"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["state"] == "rejected"

        structure = admin_client.get(f"/api/v1/projects/{pid}/structure").json()
        door = _find_item(structure, "door", door_id)
        assert door["replacement_pending"] is False
        assert door["stage"] != "needs_replacement"

    def test_write_off_closes_immediately(self, admin_client, db_session):
        pid, _, door_id, _ = _project_with_two_doors(db_session)
        rep = admin_client.post(
            f"/api/v1/doors/{door_id}/replacements", json={"reason": "lost"}
        ).json()
        r = admin_client.post(
            f"/api/v1/projects/{pid}/replacements/{rep['id']}/review",
            json={"decision": True, "fix": "write_off", "cost_bearer": "site_team"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["state"] == "closed"

        structure = admin_client.get(f"/api/v1/projects/{pid}/structure").json()
        assert _find_item(structure, "door", door_id)["replacement_pending"] is False

    def test_remake_goes_through_approved_sent_closed(self, admin_client, db_session):
        pid, _, door_id, _ = _project_with_two_doors(db_session)
        rep = admin_client.post(
            f"/api/v1/doors/{door_id}/replacements", json={"reason": "damaged_in_transit"}
        ).json()

        rep = admin_client.post(
            f"/api/v1/projects/{pid}/replacements/{rep['id']}/review",
            json={"decision": True, "fix": "remake", "cost_bearer": "factory"},
        ).json()
        assert rep["state"] == "approved"

        r = admin_client.post(f"/api/v1/projects/{pid}/replacements/{rep['id']}/sent")
        assert r.status_code == 200, r.text
        assert r.json()["state"] == "sent"
        assert r.json()["resent_on"] is not None

        r = admin_client.post(f"/api/v1/projects/{pid}/replacements/{rep['id']}/closed")
        assert r.status_code == 200, r.text
        assert r.json()["state"] == "closed"

        structure = admin_client.get(f"/api/v1/projects/{pid}/structure").json()
        assert _find_item(structure, "door", door_id)["replacement_pending"] is False

    def test_cannot_close_before_approval(self, admin_client, db_session):
        pid, _, door_id, _ = _project_with_two_doors(db_session)
        rep = admin_client.post(
            f"/api/v1/doors/{door_id}/replacements", json={"reason": "lost"}
        ).json()
        r = admin_client.post(f"/api/v1/projects/{pid}/replacements/{rep['id']}/closed")
        assert r.status_code == 409

    def test_cannot_review_twice(self, admin_client, db_session):
        pid, _, door_id, _ = _project_with_two_doors(db_session)
        rep = admin_client.post(
            f"/api/v1/doors/{door_id}/replacements", json={"reason": "lost"}
        ).json()
        admin_client.post(
            f"/api/v1/projects/{pid}/replacements/{rep['id']}/review",
            json={"decision": True, "fix": "write_off"},
        )
        r = admin_client.post(
            f"/api/v1/projects/{pid}/replacements/{rep['id']}/review",
            json={"decision": True, "fix": "write_off"},
        )
        assert r.status_code == 409


class TestWrongOpening:
    def test_fitted_elsewhere_marks_source_pending_and_receiver_inherits(
        self, admin_client, db_session
    ):
        pid, _, door_a, door_b = _project_with_two_doors(db_session)
        r = admin_client.post(
            f"/api/v1/doors/{door_a}/replacements",
            json={
                "reason": "fitted_elsewhere",
                "target_item_kind": "door",
                "target_item_id": door_b,
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["item_id"] == door_a
        assert body["target_item_id"] == door_b

        structure = admin_client.get(f"/api/v1/projects/{pid}/structure").json()
        a = _find_item(structure, "door", door_a)
        b = _find_item(structure, "door", door_b)
        assert a["replacement_pending"] is True
        assert a["stage"] == "needs_replacement"
        assert b["replacement_pending"] is False
        assert b["height"] == 2090
        assert b["width"] == 890
        assert b["dispatched_on"] is not None
        assert b["phase"] == "Installation"

    def test_fitted_from_elsewhere_is_the_mirror_report(self, admin_client, db_session):
        """Reported from B's side instead: "a door from A ended up here."
        Normalised the same way regardless of reporting direction — the
        record always names the door now missing its unit as `item`, and B
        (still in Measurement) is allowed to be the reporting item."""
        pid, _, door_a, door_b = _project_with_two_doors(db_session)
        r = admin_client.post(
            f"/api/v1/doors/{door_b}/replacements",
            json={
                "reason": "fitted_from_elsewhere",
                "target_item_kind": "door",
                "target_item_id": door_a,
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["item_id"] == door_a
        assert body["target_item_id"] == door_b

        structure = admin_client.get(f"/api/v1/projects/{pid}/structure").json()
        assert _find_item(structure, "door", door_a)["replacement_pending"] is True
        assert _find_item(structure, "door", door_b)["phase"] == "Installation"

    def test_cannot_link_to_an_already_installed_opening(self, admin_client, db_session):
        _, _, door_a, door_b = _project_with_two_doors(db_session)
        row = db_session.get(Door, door_b)
        row.phase = "Installation"
        row.status = "Installed"
        db_session.commit()

        r = admin_client.post(
            f"/api/v1/doors/{door_a}/replacements",
            json={
                "reason": "fitted_elsewhere",
                "target_item_kind": "door",
                "target_item_id": door_b,
            },
        )
        assert r.status_code == 409

    def test_cannot_link_a_door_to_a_frame(self, admin_client, db_session):
        _, flat_id, door_a, _ = _project_with_two_doors(db_session)
        frame = Frame(flat_id=flat_id, frame_type="MB", phase="Installation", status="Pending")
        db_session.add(frame)
        db_session.commit()

        r = admin_client.post(
            f"/api/v1/doors/{door_a}/replacements",
            json={
                "reason": "fitted_elsewhere",
                "target_item_kind": "frame",
                "target_item_id": frame.id,
            },
        )
        assert r.status_code == 400

    def test_target_is_required_for_an_elsewhere_reason(self, admin_client, db_session):
        _, _, door_a, _ = _project_with_two_doors(db_session)
        r = admin_client.post(
            f"/api/v1/doors/{door_a}/replacements", json={"reason": "fitted_elsewhere"}
        )
        assert r.status_code == 400


class TestAddOnSite:
    def test_creates_a_tagged_item_in_measurement(self, admin_client, db_session):
        pid, flat_id, _, _ = _project_with_two_doors(db_session)
        r = admin_client.post(
            f"/api/v1/projects/{pid}/flats/{flat_id}/items",
            json={"kind": "door", "type_code": "D4"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["added_on_site"] is True
        assert body["phase"] == "Measurement"
        assert body["kind"] == "door"

    def test_flat_must_belong_to_the_project(self, admin_client, db_session):
        pid, _, _, _ = _project_with_two_doors(db_session)
        other_pid, other_flat_id, _, _ = _project_with_two_doors(db_session)
        assert other_pid != pid
        r = admin_client.post(
            f"/api/v1/projects/{pid}/flats/{other_flat_id}/items",
            json={"kind": "door", "type_code": "D9"},
        )
        assert r.status_code == 404


class TestAccess:
    def test_unassigned_staff_cannot_list(self, staff_client, db_session):
        pid, _, _, _ = _project_with_two_doors(db_session)
        r = staff_client.get(f"/api/v1/projects/{pid}/replacements")
        assert r.status_code == 404

    def test_assigned_staff_can_report(self, admin_client, staff_client, staff_user, db_session):
        pid, _, door_id, _ = _project_with_two_doors(db_session)
        admin_client.put(f"/api/v1/projects/{pid}/staff", json={"user_ids": [staff_user.id]})
        r = staff_client.post(
            f"/api/v1/doors/{door_id}/replacements", json={"reason": "damaged_on_site"}
        )
        assert r.status_code == 200, r.text

    def test_plain_site_staff_cannot_review(
        self, admin_client, staff_client, staff_user, db_session
    ):
        pid, _, door_id, _ = _project_with_two_doors(db_session)
        admin_client.put(f"/api/v1/projects/{pid}/staff", json={"user_ids": [staff_user.id]})
        rep = admin_client.post(
            f"/api/v1/doors/{door_id}/replacements", json={"reason": "lost"}
        ).json()
        r = staff_client.post(
            f"/api/v1/projects/{pid}/replacements/{rep['id']}/review",
            json={"decision": True, "fix": "write_off"},
        )
        assert r.status_code == 403
