"""The four project PDF reports render, are gated to supervisor+admin, and 404
for a missing project.
"""

from datetime import date

import pytest

from app.models import Door, Flat, Floor, Frame, Project

REPORTS = [
    "flags-builder", "flags-carpenter", "installation", "frame-standard",
    "door-opening", "measurements-taken", "dispatch-done",
    "store-requirement", "store-dispatch-log", "store-consumables", "store-stock",
]


def _seed(db) -> int:
    project = Project(name="Report Tower", customer_name="Acme")
    db.add(project)
    db.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number="101")
    db.add(flat)
    db.flush()
    db.add_all([
        Door(flat_id=flat.id, door_type="MD", height=2100, width=900,
             phase="Installation", status="Delivered", dispatched_on=date(2026, 8, 1),
             lock_fitting=True, pending_reasons_builder="No Flooring"),
        Frame(flat_id=flat.id, frame_type="MB", wall_width=150, height=2100, width=900),
    ])
    db.commit()
    return project.id


class TestReportRendering:
    @pytest.mark.parametrize("kind", REPORTS)
    def test_report_returns_a_pdf(self, admin_client, db_session, kind):
        pid = _seed(db_session)
        r = admin_client.get(f"/api/v1/projects/{pid}/report/{kind}.pdf")
        assert r.status_code == 200, r.text
        assert r.headers["content-type"] == "application/pdf"
        assert r.content[:5] == b"%PDF-"
        assert f"{kind}-report-{pid}.pdf" in r.headers["content-disposition"]

    def test_missing_project_is_404(self, admin_client):
        r = admin_client.get("/api/v1/projects/9999/report/flags-builder.pdf")
        assert r.status_code == 404

    def test_installation_report_renders_with_an_item_awaiting_handover(
        self, admin_client, db_session
    ):
        """Exercises the new handover column / awaiting-handover metric — a
        frame with every phase-1 fitting step done but handover still pending."""
        project = Project(name="Handover Tower")
        db_session.add(project)
        db_session.flush()
        floor = Floor(project_id=project.id, floor_number="1")
        db_session.add(floor)
        db_session.flush()
        flat = Flat(floor_id=floor.id, flat_number="101")
        db_session.add(flat)
        db_session.flush()
        db_session.add(Frame(
            flat_id=flat.id, frame_type="MB", height=2100, width=900, wall_width=150,
            phase="Installation", status="Installed", dispatched_on=date(2026, 8, 1),
            jam_1st=True, jam_2nd=True, gasket_machine=True, checking_handover=False,
        ))
        db_session.commit()

        r = admin_client.get(f"/api/v1/projects/{project.id}/report/installation.pdf")
        assert r.status_code == 200, r.text
        assert r.content[:5] == b"%PDF-"

    def test_store_reports_render_with_real_data(self, admin_client, db_session):
        """Exercise the populated-table code paths, not just the empty-state
        fallback the plain REPORTS smoke test hits (no store data is seeded
        there)."""
        from app.domain.enums import StoreItemKind
        from app.models import StoreItem

        project = Project(name="Store Report Tower")
        db_session.add(project)
        db_session.flush()
        material = StoreItem(project_id=project.id, name="Hinges", kind=StoreItemKind.MATERIAL.value)
        consumable = StoreItem(project_id=project.id, name="Fevicol", kind=StoreItemKind.CONSUMABLE.value)
        db_session.add_all([material, consumable])
        db_session.commit()
        db_session.refresh(material)
        db_session.refresh(consumable)

        for item_id, qty in ((material.id, 5), (consumable.id, 3)):
            r = admin_client.post(
                f"/api/v1/projects/{project.id}/store/dispatches",
                json={"lines": [{"store_item_id": item_id, "quantity": qty}]},
            )
            assert r.status_code == 201, r.text

        for kind in ("store-requirement", "store-dispatch-log", "store-consumables", "store-stock"):
            r = admin_client.get(f"/api/v1/projects/{project.id}/report/{kind}.pdf")
            assert r.status_code == 200, r.text
            assert r.content[:5] == b"%PDF-"


class TestReportAccess:
    @pytest.mark.parametrize("kind", REPORTS)
    def test_site_staff_are_forbidden(self, staff_client, db_session, kind):
        pid = _seed(db_session)
        r = staff_client.get(f"/api/v1/projects/{pid}/report/{kind}.pdf")
        assert r.status_code == 403
