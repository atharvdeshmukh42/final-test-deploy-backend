"""The offline field app's round trip: export a site sheet, edit it, re-import.

Covers the two guard rules the field workflow depends on — dimensions locked
once an item leaves the Measurement phase, checklist flags locked until the
item is dispatched — and that a tolerance-deducted door dimension round-trips
back to the same stored value after being shown and re-entered raw.
"""

import io
from datetime import date

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.domain.enums import ItemKind, ItemStatus, Phase
from app.domain.excel.export_layout import SiteFlatExport, SiteItemExport, build_site_grid
from app.domain.excel.reader import ZipGuardConfig
from app.domain.excel.site_sheet import parse_site_sheet
from app.models import (
    Door,
    Flat,
    Floor,
    Frame,
    Project,
    ProjectRate,
    ProjectStandardFrame,
    ProjectTolerance,
)
from app.services import export_service, site_import_service

_CFG = ZipGuardConfig(100, 50 * 1024 * 1024, 100, 5000, 100)


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/test.db")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def project(db: Session) -> Project:
    project = Project(name="Test Tower", customer_name="Test")
    db.add(project)
    db.commit()
    return project


def _door(db, project, flat_number, type_code, **kwargs) -> Door:
    floor = Floor(project_id=project.id, floor_number=flat_number[:-2] or "1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number=flat_number)
    db.add(flat)
    db.flush()
    door = Door(flat_id=flat.id, door_type=type_code, **kwargs)
    db.add(door)
    db.commit()
    return door


def _frame(db, project, flat_number, type_code, **kwargs) -> Frame:
    floor = Floor(project_id=project.id, floor_number=flat_number[:-2] or "1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number=flat_number)
    db.add(flat)
    db.flush()
    frame = Frame(flat_id=flat.id, frame_type=type_code, **kwargs)
    db.add(frame)
    db.commit()
    return frame


def _grid_to_xlsx(grid: list[list[object]]) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    for row in grid:
        worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _import(db, project, data, kind):
    result = parse_site_sheet(data, _CFG, kind)
    return site_import_service.apply_site_sheet(
        db, project_id=project.id, kind=kind, result=result
    )


class TestExportParseRoundTrip:
    def test_grid_columns_survive_a_write_read_cycle(self):
        flats = [
            SiteFlatExport(
                floor_number="1",
                flat_number="101",
                items={
                    "MD": SiteItemExport(
                        dimensions={"height": 2100.0, "width": 900.0},
                        dispatched_on=None,
                        checklist={
                            "door_fitting": True,
                            "screw_hardware": False,
                            "lock_fitting": False,
                            "other_hardware": False,
                            "checking_handover": False,
                            "balance_6m": False,
                        },
                    )
                },
            )
        ]
        grid = build_site_grid(ItemKind.DOOR, flats=flats)
        data = _grid_to_xlsx(grid)

        result = parse_site_sheet(data, _CFG, ItemKind.DOOR)

        assert len(result.rows) == 1
        row = result.rows[0]
        assert row.flat_number == "101"
        assert row.type_code == "MD"
        assert row.dimensions == {"height": 2100.0, "width": 900.0}
        assert row.checklist["door_fitting"] is True
        assert row.checklist["screw_hardware"] is False

    def test_missing_workbook_sheet_columns_round_trip_openpyxl(self):
        """Sanity check that openpyxl itself preserves a written+reopened grid,
        independent of our own parser, guarding against a future dependency bump
        silently changing cell type coercion."""
        grid = build_site_grid(
            ItemKind.FRAME,
            flats=[
                SiteFlatExport(
                    floor_number="2",
                    flat_number="205",
                    items={
                        "F1": SiteItemExport(
                            dimensions={"wall_width": 230.0, "height": 2100.0, "width": 1000.0},
                            dispatched_on=None,
                            checklist={
                                "jam_1st": False, "jam_2nd": False, "gasket_machine": False,
                                "checking_handover": False, "balance_6m": False,
                            },
                        )
                    },
                )
            ],
        )
        data = _grid_to_xlsx(grid)
        reopened = load_workbook(io.BytesIO(data))
        rows = list(reopened.active.iter_rows(values_only=True))
        assert rows[0][:3] == ("Floor No.", "Flat No.", "Type")
        assert rows[1][:3] == ("2", "205", "F1")


class TestMeasurementGuard:
    def test_writes_dimensions_while_in_measurement_phase(self, db, project):
        _door(db, project, "101", "MD")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({"height": 2100.0, "width": 900.0}, None, {})},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 1
        assert summary.warnings == []
        door = db.scalars(select(Door)).first()
        assert door.height == 2100.0
        assert door.width == 900.0

    def test_blocks_dimensions_once_past_measurement_phase(self, db, project):
        door = _door(db, project, "101", "MD", height=2000.0, width=850.0, phase=Phase.INSTALLATION)
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({"height": 2100.0, "width": 900.0}, None, {})},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 0
        assert any("Measurement phase" in w.reason for w in summary.warnings)
        db.refresh(door)
        assert door.height == 2000.0
        assert door.width == 850.0

    def test_door_tolerance_round_trips_to_the_same_stored_value(self, db, project):
        db.add(
            ProjectTolerance(
                project_id=project.id, door_type="MD", height_tolerance=5.0, width_tolerance=3.0
            )
        )
        db.commit()
        _door(db, project, "101", "MD")

        # A surveyor enters the raw measured value; the stored value is
        # deducted by the project's standard tolerance for this door type.
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({"height": 2105.0, "width": 903.0}, None, {})},
                )
            ],
        )
        _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)
        door = db.scalars(select(Door)).first()
        assert door.height == 2100.0
        assert door.width == 900.0
        assert door.height_tolerance == 5.0
        assert door.width_tolerance == 3.0


class TestChecklistGuard:
    def test_blocks_checklist_before_dispatch(self, db, project):
        door = _door(db, project, "101", "MD")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({}, None, {"door_fitting": True})},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 0
        assert any("has not been dispatched" in w.reason for w in summary.warnings)
        db.refresh(door)
        assert door.door_fitting is False

    def test_writes_checklist_and_derives_status_once_dispatched(self, db, project):
        door = _door(
            db, project, "101", "MD",
            dispatched_on=date(2026, 8, 1), status=ItemStatus.DELIVERED,
        )
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {
                        "MD": SiteItemExport(
                            {}, None,
                            {
                                "door_fitting": True, "screw_hardware": True,
                                "lock_fitting": True, "other_hardware": True,
                                "checking_handover": False, "balance_6m": False,
                            },
                        )
                    },
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 1
        db.refresh(door)
        assert door.door_fitting is True
        assert door.status == ItemStatus.INSTALLED


class TestNeverCreates:
    def test_unknown_flat_or_type_is_a_warning_not_a_create(self, db, project):
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "999",
                    {"ZZ": SiteItemExport({"height": 2100.0, "width": 900.0}, None, {})},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 0
        assert len(summary.warnings) == 1
        assert db.scalars(select(Door)).first() is None


class TestFlagColumn:
    def test_absent_flag_column_leaves_pending_reasons_untouched(self, db, project):
        """A sheet with no Builder Flag column at all (e.g. an old export) must
        not be read as "clear every flag" — the column being absent means the
        field app isn't tracking flags this round, not that every issue is
        resolved."""
        door = _door(db, project, "101", "MD", pending_reasons_builder="Wall not ready")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[SiteFlatExport("1", "101", {"MD": SiteItemExport({}, None, {})})],
        )
        data = _grid_to_xlsx(grid)
        # build_site_grid always emits Builder/Carpenter Flag columns; simulate
        # an older sheet (exported before this field existed) by stripping
        # both before parsing.
        workbook = load_workbook(io.BytesIO(data))
        worksheet = workbook.active
        header = list(next(worksheet.iter_rows(values_only=True)))
        for label in ("Builder Flag", "Carpenter Flag"):
            col = next(i for i, v in enumerate(header, start=1) if v == label)
            worksheet.delete_cols(col)
            header[col - 1] = None
        buffer = io.BytesIO()
        workbook.save(buffer)

        summary = _import(db, project, buffer.getvalue(), ItemKind.DOOR)

        assert summary.items_updated == 0
        db.refresh(door)
        assert door.pending_reasons_builder == "Wall not ready"

    def test_raises_a_flag_from_the_field(self, db, project):
        door = _door(db, project, "101", "MD")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {
                        "MD": SiteItemExport(
                            {}, None, {}, pending_reasons_builder="Frame damaged in transit"
                        )
                    },
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 1
        db.refresh(door)
        assert door.pending_reasons_builder == "Frame damaged in transit"
        assert door.pending_timestamp_builder is not None

    def test_blank_flag_cell_clears_an_existing_flag(self, db, project):
        door = _door(db, project, "101", "MD", pending_reasons_builder="Wall not ready")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[SiteFlatExport("1", "101", {"MD": SiteItemExport({}, None, {})})],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 1
        db.refresh(door)
        assert door.pending_reasons_builder is None
        assert door.pending_timestamp_builder is None

    def test_raises_a_carpenter_flag_from_the_field(self, db, project):
        door = _door(db, project, "101", "MD")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({}, None, {}, pending_reasons_carpenter="Scratches on door")},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 1
        db.refresh(door)
        assert door.pending_reasons_carpenter == "Scratches on door"
        assert door.pending_timestamp_carpenter is not None
        # Builder flag is untouched by the carpenter column.
        assert door.pending_reasons_builder is None


class TestClassificationColumn:
    """A door's opening side and a frame's style travel on the site sheet, under
    the same Measurement-phase gate as the dimensions they're captured with."""

    def test_opening_side_round_trips(self, db, project):
        door = _door(db, project, "101", "MD")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({}, None, {}, opening_side="left")},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 1
        db.refresh(door)
        assert door.opening_side == "left"

    def test_frame_style_round_trips(self, db, project):
        frame = _frame(db, project, "101", "F1")
        grid = build_site_grid(
            ItemKind.FRAME,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"F1": SiteItemExport({}, None, {}, frame_style="wall_to_wall")},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.FRAME)

        assert summary.items_updated == 1
        db.refresh(frame)
        assert frame.frame_style == "wall_to_wall"

    def test_blank_cell_never_clears_an_existing_value(self, db, project):
        """Unlike a flag, a blank classification cell is "nothing to say", not
        "unset it" — the field app cannot know what the office recorded."""
        door = _door(db, project, "101", "MD", opening_side="right")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[SiteFlatExport("1", "101", {"MD": SiteItemExport({}, None, {})})],
        )
        _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        db.refresh(door)
        assert door.opening_side == "right"

    def test_unrecognised_value_warns_and_changes_nothing(self, db, project):
        door = _door(db, project, "101", "MD", opening_side="left")
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[SiteFlatExport("1", "101", {"MD": SiteItemExport({}, None, {})})],
        )
        grid[1][grid[0].index("Opening Side")] = "sideways"
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert any("Unrecognised opening side" in w.reason for w in summary.warnings)
        db.refresh(door)
        assert door.opening_side == "left"

    def test_blocked_once_past_measurement_phase(self, db, project):
        door = _door(db, project, "101", "MD", phase=Phase.INSTALLATION)
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({}, None, {}, opening_side="left")},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 0
        assert any("Measurement phase" in w.reason for w in summary.warnings)
        db.refresh(door)
        assert door.opening_side is None


class TestStandardsSheet:
    """The project defaults the field app needs offline ride along on a second
    worksheet — read-only, never imported back."""

    def test_door_workbook_carries_the_tolerance_chart(self, db, project):
        _door(db, project, "101", "MD")
        db.add(
            ProjectTolerance(
                project_id=project.id, door_type="MD", height_tolerance=5.0, width_tolerance=3.0
            )
        )
        db.commit()

        data, _ = export_service.build_site_workbook(db, project.id, ItemKind.DOOR)
        sheet = load_workbook(io.BytesIO(data))["Standards"]
        rows = list(sheet.iter_rows(values_only=True))

        assert rows[0] == ("Type", "Height Tolerance", "Width Tolerance", "Polish")
        assert ("MD", 5.0, 3.0, "No") in rows[1:]

    def test_standards_sheet_marks_polished_door_types(self, db, project):
        """Which types are polished is rate-card data, and a column is per
        sheet rather than per row — so this is how the field app knows which
        doors to show the coats on."""
        _door(db, project, "101", "MD")
        db.add(
            ProjectRate(
                project_id=project.id, item_kind=ItemKind.DOOR.value, type_code="MD",
                price_paise=100_000, has_polish=True, polish_price_paise=20_000,
            )
        )
        db.commit()

        data, _ = export_service.build_site_workbook(db, project.id, ItemKind.DOOR)
        sheet = load_workbook(io.BytesIO(data))["Standards"]
        rows = list(sheet.iter_rows(values_only=True))

        assert ("MD", None, None, "Yes") in rows[1:]

    def test_frame_workbook_carries_the_standard_frame_chart(self, db, project):
        _frame(db, project, "101", "F1")
        db.add(
            ProjectStandardFrame(
                project_id=project.id, frame_type="F1", is_enabled=True, wall_width=230.0
            )
        )
        db.commit()

        data, _ = export_service.build_site_workbook(db, project.id, ItemKind.FRAME)
        sheet = load_workbook(io.BytesIO(data))["Standards"]
        rows = list(sheet.iter_rows(values_only=True))

        assert rows[0] == ("Type", "Standard Frame", "Standard Wall Width")
        assert ("F1", "Yes", 230.0) in rows[1:]

    def test_the_extra_sheet_does_not_confuse_the_item_parser(self, db, project):
        """`_resolve_sheet_name` has to keep picking the item sheet now that the
        workbook has two — the Standards sheet has no Flat No. column, so it
        can never look like a header row."""
        _door(db, project, "101", "MD", height=2100.0, width=900.0)
        data, _ = export_service.build_site_workbook(db, project.id, ItemKind.DOOR)

        result = parse_site_sheet(data, _CFG, ItemKind.DOOR)

        assert len(result.rows) == 1
        assert result.rows[0].flat_number == "101"
        assert result.rows[0].type_code == "MD"


class TestPolishCoats:
    """The polish add-on: three extra boolean columns on the doors sheet, and
    the same handover gate the web app enforces."""

    def _dispatched_polish_door(self, db, project, **kwargs) -> Door:
        door = _door(
            db, project, "101", "MD",
            dispatched_on=date(2026, 8, 1), status=ItemStatus.DELIVERED, **kwargs,
        )
        db.add(
            ProjectRate(
                project_id=project.id, item_kind=ItemKind.DOOR.value, type_code="MD",
                price_paise=100_000, has_polish=True, polish_price_paise=20_000,
            )
        )
        db.commit()
        return door

    def test_doors_sheet_carries_the_three_coat_columns(self):
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[SiteFlatExport("1", "101", {"MD": SiteItemExport({}, None, {})})],
        )
        assert grid[0][-3:] == ["Filler Coat", "Second Coat", "Final Coat"]

    def test_frames_sheet_has_no_coat_columns(self):
        """Polish is door-only — a frame sheet must not sprout the columns."""
        grid = build_site_grid(
            ItemKind.FRAME,
            flats=[SiteFlatExport("1", "101", {"F1": SiteItemExport({}, None, {})})],
        )
        assert not any("Coat" in str(h) for h in grid[0])

    def test_coats_ticked_offline_are_written(self, db, project):
        door = self._dispatched_polish_door(db, project)
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({}, None, {
                        "polish_filler_coat": True, "polish_second_coat": True,
                        "polish_final_coat": False,
                    })},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.items_updated == 1
        db.refresh(door)
        assert door.polish_filler_coat is True
        assert door.polish_second_coat is True
        assert door.polish_final_coat is False

    def test_handover_is_blocked_until_all_three_coats_are_done(self, db, project):
        """The same rule item_service enforces on a single edit. The warning has
        to name the real reason, not the importer's default guess."""
        door = self._dispatched_polish_door(db, project, polish_filler_coat=True)
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({}, None, {
                        "door_fitting": True, "screw_hardware": True, "lock_fitting": True,
                        "other_hardware": True, "checking_handover": True,
                        "polish_filler_coat": True, "polish_second_coat": False,
                        "polish_final_coat": False,
                    })},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert any("before handover" in w.reason for w in summary.warnings)
        db.refresh(door)
        assert door.checking_handover is False

    def test_a_door_without_polish_is_unaffected_by_the_columns(self, db, project):
        """No rate card, so no polish: handover must still go through even
        though the coats are all False in the sheet."""
        door = _door(
            db, project, "101", "MD",
            dispatched_on=date(2026, 8, 1), status=ItemStatus.DELIVERED,
        )
        grid = build_site_grid(
            ItemKind.DOOR,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {"MD": SiteItemExport({}, None, {
                        "door_fitting": True, "screw_hardware": True, "lock_fitting": True,
                        "other_hardware": True, "checking_handover": True,
                    })},
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.DOOR)

        assert summary.warnings == []
        db.refresh(door)
        assert door.checking_handover is True
        assert door.status == ItemStatus.CHECKED_DONE


class TestFrameSiteSheet:
    def test_writes_wall_width_without_tolerance_deduction(self, db, project):
        _frame(db, project, "101", "F1")

        grid = build_site_grid(
            ItemKind.FRAME,
            flats=[
                SiteFlatExport(
                    "1", "101",
                    {
                        "F1": SiteItemExport(
                            {"wall_width": 230.0, "height": 2100.0, "width": 1000.0}, None, {}
                        )
                    },
                )
            ],
        )
        summary = _import(db, project, _grid_to_xlsx(grid), ItemKind.FRAME)

        assert summary.items_updated == 1
        frame = db.scalars(select(Frame)).first()
        assert frame.wall_width == 230.0
        assert frame.height == 2100.0
        assert frame.width == 1000.0
