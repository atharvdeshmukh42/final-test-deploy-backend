"""End-to-end: upload the planner's real exports through the HTTP endpoints.

Exercises the whole path — multipart upload, header-driven inference, and the
database write — with the exact files that the old positional importer rejected.
"""

import io
from datetime import date

from openpyxl import Workbook
from sqlalchemy import select

from app.models import Door, Flat, Floor

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _dispatch_sheet(rows) -> bytes:
    """rows: (flat_no, type_code, date)."""
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Sr.no", "Flat No", "Door", "Date"])
    for i, (flat, type_code, when) in enumerate(rows, start=1):
        worksheet.append([i, flat, type_code, when])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _new_project(client) -> int:
    r = client.post("/api/v1/projects", json={"name": "Planner Tower"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _upload(client, project_id: int, kind: str, data: bytes):
    return client.post(
        f"/api/v1/projects/{project_id}/imports/{kind}",
        files={"file": (f"{kind}.xlsx", data, _XLSX)},
    )


class TestPlannerImportEndpoints:
    def test_building_plan_upload_creates_doors(
        self, supervisor_client, planner_building_bytes
    ):
        pid = _new_project(supervisor_client)
        r = _upload(supervisor_client, pid, "building-plan", planner_building_bytes)
        assert r.status_code == 200, r.text
        summary = r.json()
        assert summary["report"] == "building-plan"
        # 45 flats x 7 doors + 45 flats x 5 doors = 540 doors across 90 flats.
        assert summary["items_created"] == 540
        assert summary["flats_created"] == 90

        # The rate card now reflects exactly the door types the project contains.
        card = supervisor_client.get(f"/api/v1/projects/{pid}/rates").json()
        door_types = {r["type_code"] for r in card["rates"] if r["item_kind"] == "door"}
        assert door_types == {"MD", "MB", "CB", "GB", "MT", "CT", "GT"}

    def test_frame_report_upload_creates_frames(
        self, supervisor_client, planner_frame_bytes
    ):
        pid = _new_project(supervisor_client)
        r = _upload(supervisor_client, pid, "frame-plan", planner_frame_bytes)
        assert r.status_code == 200, r.text
        # 4 flats x 1 frame + 24 flats x 2 frames = 52 frames (matches the planner total).
        assert r.json()["items_created"] == 52

    def test_reupload_is_idempotent(self, supervisor_client, planner_building_bytes):
        pid = _new_project(supervisor_client)
        _upload(supervisor_client, pid, "building-plan", planner_building_bytes)
        again = _upload(supervisor_client, pid, "building-plan", planner_building_bytes)
        assert again.status_code == 200
        assert again.json()["items_created"] == 0

    def test_export_after_import_round_trips_over_http(
        self, supervisor_client, planner_building_bytes
    ):
        pid = _new_project(supervisor_client)
        _upload(supervisor_client, pid, "building-plan", planner_building_bytes)

        exported = supervisor_client.get(f"/api/v1/projects/{pid}/export/building-plan")
        assert exported.status_code == 200
        assert exported.headers["content-type"] == _XLSX
        assert exported.content[:2] == b"PK"  # a real .xlsx (zip) payload

        # Re-importing the exported file changes nothing.
        reimport = _upload(supervisor_client, pid, "building-plan", exported.content)
        assert reimport.status_code == 200
        assert reimport.json()["items_created"] == 0


class TestDispatchAndInstallGate:
    def test_dispatch_doors_marks_delivered(
        self, supervisor_client, db_session, planner_building_bytes
    ):
        pid = _new_project(supervisor_client)
        _upload(supervisor_client, pid, "building-plan", planner_building_bytes)
        sheet = _dispatch_sheet([("101", "MD", date(2026, 8, 1))])
        r = _upload(supervisor_client, pid, "dispatch-doors", sheet)
        assert r.status_code == 200, r.text
        assert r.json()["items_updated"] == 1
        door = db_session.scalars(
            select(Door).join(Flat).where(Flat.flat_number == "101", Door.door_type == "MD")
        ).first()
        assert door.dispatched_on is not None

    def test_installation_is_blocked_until_dispatched(
        self, supervisor_client, db_session, planner_building_bytes
    ):
        pid = _new_project(supervisor_client)
        _upload(supervisor_client, pid, "building-plan", planner_building_bytes)
        door_id = db_session.scalars(
            select(Door).join(Flat).where(Flat.flat_number == "101", Door.door_type == "MD")
        ).first().id

        blocked = supervisor_client.put(
            f"/api/v1/doors/{door_id}/installation", json={"door_fitting": True}
        )
        assert blocked.status_code == 409, blocked.text

        _upload(
            supervisor_client,
            pid,
            "dispatch-doors",
            _dispatch_sheet([("101", "MD", date(2026, 8, 1))]),
        )
        ok = supervisor_client.put(
            f"/api/v1/doors/{door_id}/installation", json={"door_fitting": True}
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["door_fitting"] is True
        assert ok.json()["delivered"] is True

    def test_real_planner_dispatch_report_uploads_over_http(
        self, supervisor_client, db_session, planner_dispatch_bytes
    ):
        """The actual dispatch report the planner produces (merged title row,
        blank row, Sr No/Height/Width/Qty columns, text DD-MM-YYYY dates, a
        'Total' footer) round-trips through the real multipart upload endpoint."""
        pid = _new_project(supervisor_client)
        floor = Floor(project_id=pid, floor_number="4")
        db_session.add(floor)
        db_session.flush()
        flat = Flat(floor_id=floor.id, flat_number="403")
        db_session.add(flat)
        db_session.flush()
        db_session.add(Door(flat_id=flat.id, door_type="CB"))
        db_session.commit()

        r = _upload(supervisor_client, pid, "dispatch-doors", planner_dispatch_bytes)
        assert r.status_code == 200, r.text
        summary = r.json()
        assert summary["items_updated"] == 1
        # The other 12 rows reference flats this project doesn't have — skipped
        # with a warning, never a crash or a rejected upload.
        assert summary["rows_skipped"] == 12

        door = db_session.scalars(
            select(Door).join(Flat).where(Flat.flat_number == "403", Door.door_type == "CB")
        ).first()
        assert door.dispatched_on == date(2026, 8, 3)
        assert door.status == "Delivered"
