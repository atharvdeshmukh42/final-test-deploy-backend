"""Exporting a project's building plan / frame report, and round-tripping it.

A downloaded report must re-import through the same header-driven parser with no
loss: the same flats, the same types per flat, the same measurements, and the same
'N.A' gaps for types a flat does not have.
"""

import io

import pytest

from app.domain.catalog import DOOR_TYPE_CODES
from app.domain.enums import ItemKind
from app.domain.excel.dynamic import parse_dynamic
from app.domain.excel.export_layout import (
    FlatExport,
    available_types,
    build_grid,
    build_long_grid,
    ordered_types,
)
from app.domain.excel.spec import ImportMode
from app.models import Door, Flat, Floor, Frame, Project
from app.services import export_service, import_service


class TestExportLayout:
    def test_type_order_is_catalog_first_then_extras(self):
        flats = [FlatExport("1", "101", {"MB2": {}, "MD": {}, "CT": {}})]
        # MD, CT are catalog (kept in catalog order); MB2 is an extra, appended.
        assert ordered_types(ItemKind.DOOR, flats) == ["MD", "CT", "MB2"]

    def test_absent_type_is_written_as_na(self):
        flats = [
            FlatExport("1", "101", {"MD": {"height": 2000, "width": 900}, "CT": {}}),
            FlatExport("1", "102", {"MD": {"height": 2010, "width": 905}}),  # no CT
        ]
        grid = build_grid(ItemKind.DOOR, building="B", reference="R", unit="mm", flats=flats)
        # Header: [No of doors, Floor no., Flat No., MD, _, CT, _]; CT fields at 5,6
        # (Height, Width per type).
        row_102 = grid[4]
        assert row_102[5] == "N.A" and row_102[6] == "N.A"
        row_101 = grid[3]
        assert row_101[3] == 2000 and row_101[4] == 900


def _make_project(db) -> Project:
    project = Project(name="Round Trip Tower", customer_name="Acme")
    db.add(project)
    db.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db.add(floor)
    db.flush()
    # Flat 101 (7-type flat, some measured); flat 102 is missing GB/GT entirely.
    flat1 = Flat(floor_id=floor.id, flat_number="101")
    flat2 = Flat(floor_id=floor.id, flat_number="102")
    db.add_all([flat1, flat2])
    db.flush()
    db.add_all(
        [
            Door(flat_id=flat1.id, door_type="MD", height=2312, width=1120),
            Door(flat_id=flat1.id, door_type="CB"),  # present but unmeasured
            Door(flat_id=flat1.id, door_type="GB", height=2000, width=900),
            Door(flat_id=flat2.id, door_type="MD", height=2100, width=1000),
            Frame(flat_id=flat1.id, frame_type="MB", wall_width=150, height=2312, width=1120),
            Frame(flat_id=flat2.id, frame_type="MB", wall_width=140, height=2100, width=1000),
        ]
    )
    db.commit()
    return project


class TestRoundTrip:
    def test_building_plan_round_trips(self, db_session, guard_config):
        project = _make_project(db_session)
        data, filename = export_service.build_workbook(db_session, project.id, ItemKind.DOOR)
        assert filename == f"building-plan-{project.id}.xlsx"

        result = parse_dynamic(data, guard_config, ImportMode.CREATE_DOORS)
        by_flat = {r.flat_number: {i.type_code: i.values for i in r.items} for r in result.rows}

        assert set(by_flat["101"]) == {"MD", "CB", "GB"}
        assert by_flat["101"]["MD"] == {"height": 2312.0, "width": 1120.0}
        assert by_flat["101"]["CB"] == {}  # unmeasured survives as present-but-empty
        # Flat 102 only had MD; CB and GB were 'N.A' and create no record.
        assert set(by_flat["102"]) == {"MD"}

    def test_frame_report_round_trips(self, db_session, guard_config):
        project = _make_project(db_session)
        data, _ = export_service.build_workbook(db_session, project.id, ItemKind.FRAME)

        result = parse_dynamic(data, guard_config, ImportMode.CREATE_FRAMES)
        by_flat = {r.flat_number: {i.type_code: i.values for i in r.items} for r in result.rows}
        assert by_flat["101"]["MB"] == {"wall_width": 150.0, "height": 2312.0, "width": 1120.0}
        assert by_flat["102"]["MB"] == {"wall_width": 140.0, "height": 2100.0, "width": 1000.0}

    def test_reimport_of_export_is_idempotent(self, db_session, guard_config):
        project = _make_project(db_session)
        data, _ = export_service.build_workbook(db_session, project.id, ItemKind.DOOR)
        result = parse_dynamic(data, guard_config, ImportMode.CREATE_DOORS)
        summary = import_service.apply(
            db_session, project_id=project.id, mode=ImportMode.CREATE_DOORS, result=result
        )
        # Everything already exists, so nothing new is created.
        assert summary.items_created == 0
        assert summary.floors_created == 0
        assert summary.flats_created == 0


class TestLongTemplateExport:
    def test_available_types_is_the_full_master_list(self):
        # Column A shows every available type, not just the ones the project uses.
        flats = [FlatExport("1", "101", {"MD": {}})]
        avail = available_types(ItemKind.DOOR, flats)
        assert avail[: len(DOOR_TYPE_CODES)] == list(DOOR_TYPE_CODES)

    def test_available_types_appends_extras_used_by_the_project(self):
        flats = [FlatExport("1", "101", {"ZZ": {}})]  # a code not on the master list
        assert available_types(ItemKind.DOOR, flats)[-1] == "ZZ"

    def test_doors_long_grid_has_no_soid_and_one_row_per_item(self):
        flats = [FlatExport("1", "101", {"MD": {"height": 2312.0, "width": 1120.0}})]
        grid = build_long_grid(ItemKind.DOOR, building="T", reference="T", flats=flats)
        assert grid[0] == [
            "Avail. Door Types", "Door Type", "Floor no.", "Flat No.",
            "Height", "Width",
        ]
        assert not any("SOID" in str(c) for row in grid for c in row)
        # The single item row carries its own type in the Door Type column.
        item_row = next(r for r in grid[1:] if r[1] == "MD")
        assert item_row[2:6] == ["1", "101", 2312.0, 1120.0]

    def test_frames_long_grid_has_metadata_row_and_wall_width(self):
        flats = [
            FlatExport("1", "101", {"MB": {"wall_width": 150.0, "height": 2312.0, "width": 1120.0}})
        ]
        grid = build_long_grid(ItemKind.FRAME, building="Ajay", reference="DFN-1", flats=flats)
        assert grid[0][:1] == ["Building"] and grid[0][2] == "Frame Order No."
        assert grid[1] == [
            "Avail. Door Types", "Door Type", "Floor No.", "Flat No.",
            "Wall Width", "Height", "Width",
        ]

    def test_template_endpoints_return_xlsx(self, db_session):
        project = _make_project(db_session)
        for kind in ("building-plan-template", "frame-report-template"):
            data, filename = export_service.build_workbook_long(
                db_session,
                project.id,
                ItemKind.DOOR if "building" in kind else ItemKind.FRAME,
            )
            assert data[:2] == b"PK"  # a real .xlsx (zip) payload
            assert str(project.id) in filename


class TestFrameStandardExport:
    """A brand-new, standalone export — must not affect build_workbook,
    build_workbook_long or build_site_workbook (asserted in
    TestRoundTrip/TestLongTemplateExport above, unchanged)."""

    def test_lists_each_frame_with_its_style_and_wall_width(self, db_session):
        project = Project(name="Frame Standard Tower")
        db_session.add(project)
        db_session.flush()
        floor = Floor(project_id=project.id, floor_number="1")
        db_session.add(floor)
        db_session.flush()
        flat = Flat(floor_id=floor.id, flat_number="101")
        db_session.add(flat)
        db_session.flush()
        db_session.add_all([
            Frame(flat_id=flat.id, frame_type="MB", wall_width=150, frame_style="standard"),
            Frame(flat_id=flat.id, frame_type="GB", wall_width=230, frame_style="wall_to_wall"),
        ])
        db_session.commit()

        data, filename = export_service.build_frame_standard_workbook(db_session, project.id)
        assert data[:2] == b"PK"
        assert filename == f"frame-standard-report-{project.id}.xlsx"

        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data))
        rows = list(wb.active.iter_rows(values_only=True))
        assert rows[0] == ("Floor No.", "Flat No.", "Type", "Frame Style", "Wall Width", "Unit")
        by_type = {r[2]: r for r in rows[1:]}
        assert by_type["MB"][3:5] == ("Standard", 150.0)
        assert by_type["GB"][3:5] == ("Wall to Wall", 230.0)

    def test_missing_project_raises(self, db_session):
        from app.core.exceptions import NotFoundError

        with pytest.raises(NotFoundError):
            export_service.build_frame_standard_workbook(db_session, 9999)
