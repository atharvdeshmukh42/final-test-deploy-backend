"""The item activity log: flags, sub-task ticks and dispatch are recorded with an
actor, surface on the project feed and the per-item timeline, and the flag dialog
gets phase-specific quick-pick reasons.
"""

from datetime import date

from app.models import Door, Flat, Floor, Frame, ItemEvent, Project


def _project_with_items(db) -> tuple[int, int, int]:
    """A project with one delivered door and one delivered frame. Returns
    (project_id, door_id, frame_id)."""
    project = Project(name="History Tower", customer_name="Acme")
    db.add(project)
    db.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number="201")
    db.add(flat)
    db.flush()
    door = Door(flat_id=flat.id, door_type="MD", phase="Installation", status="Delivered",
                dispatched_on=date(2026, 8, 1))
    frame = Frame(flat_id=flat.id, frame_type="MB", phase="Installation", status="Delivered",
                  dispatched_on=date(2026, 8, 1))
    db.add_all([door, frame])
    db.commit()
    return project.id, door.id, frame.id


class TestFlagHistory:
    def test_flagging_records_an_event_with_actor_and_label(self, admin_client, db_session):
        pid, door_id, _ = _project_with_items(db_session)

        r = admin_client.put(
            f"/api/v1/doors/{door_id}/pending-reasons",
            json={"pending_reasons": "No Flooring"},
        )
        assert r.status_code == 200, r.text

        feed = admin_client.get(f"/api/v1/projects/{pid}/activity").json()
        assert len(feed) == 1
        event = feed[0]
        assert event["event_type"] == "flagged"
        assert event["detail"] == "Builder: No Flooring"
        assert event["item_label"] == "MD · Flat 201"
        assert event["actor_label"] == "admin"

    def test_clearing_a_flag_records_a_separate_event(self, admin_client, db_session):
        pid, door_id, _ = _project_with_items(db_session)
        admin_client.put(
            f"/api/v1/doors/{door_id}/pending-reasons", json={"pending_reasons": "No Gypsum"}
        )
        admin_client.put(
            f"/api/v1/doors/{door_id}/pending-reasons", json={"pending_reasons": None}
        )

        feed = admin_client.get(f"/api/v1/projects/{pid}/activity").json()
        assert [e["event_type"] for e in feed] == ["flag_cleared", "flagged"]

    def test_clearing_an_unflagged_item_records_nothing(self, admin_client, db_session):
        pid, door_id, _ = _project_with_items(db_session)
        admin_client.put(
            f"/api/v1/doors/{door_id}/pending-reasons", json={"pending_reasons": None}
        )
        assert admin_client.get(f"/api/v1/projects/{pid}/activity").json() == []


class TestInstallationHistory:
    def test_ticking_a_subtask_records_a_done_event(self, admin_client, db_session):
        pid, door_id, _ = _project_with_items(db_session)

        r = admin_client.put(
            f"/api/v1/doors/{door_id}/installation", json={"lock_fitting": True}
        )
        assert r.status_code == 200, r.text

        timeline = admin_client.get(f"/api/v1/doors/{door_id}/history").json()
        assert len(timeline) == 1
        assert timeline[0]["event_type"] == "subtask_done"
        assert timeline[0]["detail"] == "Lock Fitting"

    def test_unchanged_subtask_is_not_recorded(self, admin_client, db_session):
        pid, door_id, _ = _project_with_items(db_session)
        admin_client.put(f"/api/v1/doors/{door_id}/installation", json={"lock_fitting": True})
        # Re-send the same value: no flip, no event.
        admin_client.put(f"/api/v1/doors/{door_id}/installation", json={"lock_fitting": True})

        timeline = admin_client.get(f"/api/v1/doors/{door_id}/history").json()
        assert len(timeline) == 1

    def test_completing_all_phase1_records_the_installed_milestone(self, admin_client, db_session):
        pid, door_id, _ = _project_with_items(db_session)
        admin_client.put(
            f"/api/v1/doors/{door_id}/installation",
            json={"door_fitting": True, "screw_hardware": True,
                  "lock_fitting": True, "other_hardware": True},
        )
        types = {e["event_type"] for e in admin_client.get(
            f"/api/v1/doors/{door_id}/history"
        ).json()}
        assert "installed" in types


class TestDispatchHistory:
    def test_dispatch_records_dispatched_events(self, db_session, admin_user):
        from app.domain.enums import ItemKind
        from app.domain.excel.long import LongResult, LongRow
        from app.services import dispatch_service

        pid, _, frame_id = _project_with_items(db_session)
        frame = db_session.get(Frame, frame_id)
        # Undo the seeded dispatch so apply_dispatch marks it afresh.
        frame.dispatched_on = None
        frame.status = "Pending"
        db_session.commit()

        result = LongResult(rows=[
            LongRow(row_index=2, flat_number="201", floor_number="1",
                    type_code="MB", dispatched_on=date(2026, 8, 2)),
        ])
        summary = dispatch_service.apply_dispatch(
            db_session, project_id=pid, kind=ItemKind.FRAME, result=result, actor=admin_user,
        )
        assert summary.items_updated == 1
        events = db_session.query(ItemEvent).filter(ItemEvent.event_type == "dispatched").all()
        assert len(events) == 1
        assert events[0].actor_label == "admin"
        assert events[0].item_label == "MB · Flat 201"


class TestMetaFlagReasons:
    def test_flag_reasons_are_split_by_phase(self, admin_client):
        meta = admin_client.get("/api/v1/meta/installation").json()
        assert "No Gypsum" in meta["flag_reasons"]["measurement"]
        assert "No Flooring" in meta["flag_reasons"]["installation"]

    def test_carpenter_flag_reasons_are_split_by_kind(self, admin_client):
        meta = admin_client.get("/api/v1/meta/installation").json()
        assert "Frame Damaged" in meta["carpenter_flag_reasons"]["frame"]
        assert "Door Damage" in meta["carpenter_flag_reasons"]["door"]


class TestSummaryDashboard:
    def test_summary_carries_stage_funnel_and_status_breakdown(self, admin_client, db_session):
        pid, door_id, _ = _project_with_items(db_session)
        admin_client.put(f"/api/v1/doors/{door_id}/installation", json={"lock_fitting": True})

        summary = admin_client.get(f"/api/v1/projects/{pid}/summary").json()
        assert summary["dispatched_count"] == 2
        lock = next(s for s in summary["install_stages"]
                    if s["kind"] == "door" and s["field"] == "lock_fitting")
        assert lock["done"] == 1 and lock["total"] == 1
        assert any(s["status"] == "Delivered" for s in summary["by_status"])
        # install_stages is fitting-only now: handover never appears as a rung.
        assert not any(s["field"] == "checking_handover" for s in summary["install_stages"])

    def test_summary_reports_measured_not_dispatched_and_handover_counts(
        self, admin_client, db_session
    ):
        # One door still in Measurement (unmeasured), one delivered frame — so
        # the door counts toward not-dispatched, not measured.
        project = Project(name="Pipeline Tower")
        db_session.add(project)
        db_session.flush()
        floor = Floor(project_id=project.id, floor_number="1")
        db_session.add(floor)
        db_session.flush()
        flat = Flat(floor_id=floor.id, flat_number="101")
        db_session.add(flat)
        db_session.flush()
        door = Door(flat_id=flat.id, door_type="MD", phase="Production", status="Pending")
        frame = Frame(flat_id=flat.id, frame_type="MB", phase="Installation",
                      status="Delivered", dispatched_on=date(2026, 8, 1))
        db_session.add_all([door, frame])
        db_session.commit()

        summary = admin_client.get(f"/api/v1/projects/{project.id}/summary").json()
        assert summary["measured_count"] == 0
        assert summary["not_dispatched_count"] == 1  # the door: past Measurement, not delivered
        assert summary["handover_count"] == 0

        # Complete every phase-1 fitting step on the frame -> it awaits handover.
        for field in ("jam_1st", "jam_2nd", "gasket_machine"):
            admin_client.put(f"/api/v1/frames/{frame.id}/installation", json={field: True})

        summary = admin_client.get(f"/api/v1/projects/{project.id}/summary").json()
        assert summary["handover_count"] == 1

    def test_item_exposes_stage_and_install_pct(self, admin_client, db_session):
        pid, _door_id, frame_id = _project_with_items(db_session)
        for field in ("jam_1st", "jam_2nd", "gasket_machine"):
            admin_client.put(f"/api/v1/frames/{frame_id}/installation", json={field: True})

        structure = admin_client.get(f"/api/v1/projects/{pid}/structure").json()
        frame = structure["floors"][0]["flats"][0]["frames"][0]
        assert frame["stage"] == "handover"
        assert frame["install_pct"] == 100
        # The payout-weighted number is untouched: 80 (fitting) out of 100.
        assert frame["progress_pct"] == 80
