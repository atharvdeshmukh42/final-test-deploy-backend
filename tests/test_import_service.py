"""Applying parsed reports to the database: create imports, dispatch, and the
installation gate.

Building plan and frame report are read header-driven from the planner's real
exports; dispatch is the normalised one-row-per-item sheet.
"""

import io
from datetime import date

import pytest
from openpyxl import Workbook
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import ConflictError
from app.db.base import Base
from app.domain.enums import ItemKind, ItemStatus, Phase
from app.domain.excel.dynamic import parse_dynamic
from app.domain.excel.long import parse_long
from app.domain.excel.reader import ZipGuardConfig
from app.domain.excel.spec import ImportMode
from app.models import Door, Flat, Floor, Frame, Project
from app.schemas.item import DoorInstallationUpdate
from app.services import dispatch_service, import_service, item_service
from app.services.item_service import DOOR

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


def _import(db, project, data, mode):
    return import_service.apply(
        db, project_id=project.id, mode=mode, result=parse_dynamic(data, _CFG, mode)
    )


def _dispatch_sheet(rows, *, with_date=True) -> bytes:
    """rows: (flat_no, type_code, date|None)."""
    header = ["Sr.no", "Flat No", "Door", "Height", "Width", "Qty"]
    if with_date:
        header.append("Date")
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(header)
    for i, (flat, type_code, when) in enumerate(rows, start=1):
        row = [i, flat, type_code, None, None, 1]
        if with_date:
            row.append(when)
        worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _dispatch(db, project, kind, data):
    return dispatch_service.apply_dispatch(
        db, project_id=project.id, kind=kind, result=parse_long(data, _CFG)
    )


def _door(db, flat_number, type_code):
    return db.scalars(
        select(Door).join(Flat).where(Flat.flat_number == flat_number, Door.door_type == type_code)
    ).first()


class TestBuildingPlanImport:
    def test_creates_the_full_hierarchy(self, db, project, planner_building_bytes):
        summary = _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        assert summary.floors_created == 15
        assert summary.flats_created == 90
        assert summary.items_created == 540
        assert db.scalar(select(func.count()).select_from(Floor)) == 15
        assert db.scalar(select(func.count()).select_from(Door)) == 540

    def test_import_is_idempotent(self, db, project, planner_building_bytes):
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        before = db.scalar(select(func.count()).select_from(Door))
        again = _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        assert db.scalar(select(func.count()).select_from(Door)) == before
        assert again.items_created == 0
        assert again.floors_created == 0 and again.flats_created == 0

    def test_stores_open_type_codes(self, db, project, planner_building_qty_bytes):
        _import(db, project, planner_building_qty_bytes, ImportMode.CREATE_DOORS)
        stored = {t for (t,) in db.execute(select(Door.door_type).distinct())}
        assert {"MB2", "MB3", "MT2", "MT3"} <= stored

    def test_reimport_does_not_clobber_dimensions_past_measurement_phase(
        self, db, project, planner_building_bytes
    ):
        """Once an item has left the Measurement phase, re-uploading the same
        building-plan file must leave its recorded dimensions untouched — the same
        rule item_service.update_measurements already enforces on single edits."""
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        door = _door(db, "101", "MD")
        door.height, door.width = 2100.0, 900.0
        door.phase = Phase.INSTALLATION
        db.commit()

        again = _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)

        db.refresh(door)
        assert door.height == 2100.0
        assert door.width == 900.0
        assert again.items_updated == 0
        assert any("Measurement phase" in w.reason for w in again.warnings)


class TestFramePlanImport:
    def test_creates_frames_for_every_flat(self, db, project, planner_frame_bytes):
        summary = _import(db, project, planner_frame_bytes, ImportMode.CREATE_FRAMES)
        assert summary.flats_created == 28
        assert db.scalar(select(func.count()).select_from(Frame)) == 52

    def test_is_idempotent(self, db, project, planner_frame_bytes):
        _import(db, project, planner_frame_bytes, ImportMode.CREATE_FRAMES)
        before = db.scalar(select(func.count()).select_from(Frame))
        again = _import(db, project, planner_frame_bytes, ImportMode.CREATE_FRAMES)
        assert db.scalar(select(func.count()).select_from(Frame)) == before
        assert again.items_created == 0


class TestDispatch:
    def test_marks_matching_items_dispatched(self, db, project, planner_building_bytes):
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        when = date(2026, 8, 1)
        summary = _dispatch(
            db, project, ItemKind.DOOR, _dispatch_sheet([("101", "MD", when), ("101", "MB", when)])
        )
        assert summary.items_updated == 2
        door = _door(db, "101", "MD")
        assert door.dispatched_on == when
        assert door.status == ItemStatus.DELIVERED

    def test_is_idempotent_leaves_already_dispatched_untouched(
        self, db, project, planner_building_bytes
    ):
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        sheet = _dispatch_sheet([("101", "MD", date(2026, 8, 1))])
        first = _dispatch(db, project, ItemKind.DOOR, sheet)
        assert first.items_updated == 1
        again = _dispatch(
            db, project, ItemKind.DOOR, _dispatch_sheet([("101", "MD", date(2026, 9, 9))])
        )
        assert again.items_updated == 0
        assert _door(db, "101", "MD").dispatched_on == date(2026, 8, 1)

    def test_warns_and_skips_rows_not_in_project(self, db, project, planner_building_bytes):
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        summary = _dispatch(
            db,
            project,
            ItemKind.DOOR,
            _dispatch_sheet([("9999", "MD", None), ("101", "STORE", None)]),
        )
        assert summary.items_updated == 0
        assert summary.rows_skipped == 2
        assert len(summary.warnings) == 2

    def test_creates_no_items(self, db, project):
        summary = _dispatch(db, project, ItemKind.DOOR, _dispatch_sheet([("101", "MD", None)]))
        assert summary.items_created == 0
        assert db.scalar(select(func.count()).select_from(Door)) == 0

    def test_falls_back_to_import_date_when_no_date_column(
        self, db, project, planner_building_bytes
    ):
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        _dispatch(
            db, project, ItemKind.DOOR, _dispatch_sheet([("101", "MD", None)], with_date=False)
        )
        assert _door(db, "101", "MD").dispatched_on == date.today()

    def test_reads_the_real_planner_dispatch_report(self, db, project, planner_dispatch_bytes):
        """The actual dispatch report the planner produces: a merged title row, a
        blank row, 'Sr No / Flat No / Door / Height / Width / Qty / Dispatch
        Date', text dates as DD-MM-YYYY, a flat repeated for its several door
        types, and a 'Total' footer row. Every one of its 13 rows must dispatch
        cleanly against a project whose flats mirror the sheet."""
        rows = [
            ("4", "403", "CB"), ("5", "505", "MB"), ("7", "704", "CB"), ("8", "802", "CB"),
            ("9", "905", "MB"), ("10", "1001", "MB"), ("10", "1006", "GB"), ("11", "1105", "MB"),
            ("12", "1203", "CB"), ("15", "1501", "CB"), ("15", "1501", "MB"), ("15", "1501", "GB"),
            ("18", "1804", "MB"),
        ]
        floors: dict[str, Floor] = {}
        flats: dict[tuple[str, str], Flat] = {}
        for floor_no, flat_no, type_code in rows:
            floor = floors.setdefault(
                floor_no, Floor(project_id=project.id, floor_number=floor_no)
            )
            db.add(floor)
            db.flush()
            flat = flats.setdefault(
                (floor_no, flat_no), Flat(floor_id=floor.id, flat_number=flat_no)
            )
            db.add(flat)
            db.flush()
            db.add(Door(flat_id=flat.id, door_type=type_code))
        db.commit()

        summary = _dispatch(db, project, ItemKind.DOOR, planner_dispatch_bytes)

        assert summary.rows_processed == 13
        assert summary.warnings == []
        assert summary.items_updated == 13
        for _floor_no, flat_no, type_code in rows:
            door = _door(db, flat_no, type_code)
            assert door.dispatched_on == date(2026, 8, 3)
            assert door.status == ItemStatus.DELIVERED


class TestInstallationGate:
    def test_cannot_install_before_dispatch(self, db, project, planner_building_bytes):
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        door = db.scalars(select(Door)).first()
        with pytest.raises(ConflictError):
            item_service.update_installation(
                db, DOOR, door.id, DoorInstallationUpdate(door_fitting=True)
            )

    def test_can_install_after_dispatch(self, db, project, planner_building_bytes):
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        door = _door(db, "101", "MD")
        _dispatch(db, project, ItemKind.DOOR, _dispatch_sheet([("101", "MD", date(2026, 8, 1))]))
        updated = item_service.update_installation(
            db, DOOR, door.id, DoorInstallationUpdate(door_fitting=True)
        )
        assert updated.door_fitting is True


class TestDefaults:
    def test_new_doors_start_in_measurement_pending(self, db, project, planner_building_bytes):
        _import(db, project, planner_building_bytes, ImportMode.CREATE_DOORS)
        door = db.scalars(select(Door)).first()
        assert door.phase == Phase.MEASUREMENT
        assert door.status == ItemStatus.PENDING
        assert door.dispatched_on is None
