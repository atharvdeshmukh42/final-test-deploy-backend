"""Per-project tolerance chart, and tolerance-deducted door measurements."""

from app.domain.enums import Phase
from app.models import Door, Flat, Floor, Project
from app.schemas.item import DoorMeasurementUpdate
from app.schemas.tolerance import ToleranceInput
from app.services import item_service, tolerance_service
from app.services.item_service import DOOR


def _project_with_door(db, door_type: str = "MD") -> tuple[Project, Door]:
    project = Project(name="Tolerance Tower")
    db.add(project)
    db.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number="101")
    db.add(flat)
    db.flush()
    door = Door(flat_id=flat.id, door_type=door_type, phase=Phase.MEASUREMENT, status="Pending")
    db.add(door)
    db.commit()
    return project, door


class TestToleranceCard:
    def test_lists_door_types_present_unset(self, db_session):
        project, _ = _project_with_door(db_session, "MD")
        card = tolerance_service.read_card(db_session, project.id)
        assert [t.door_type for t in card.tolerances] == ["MD"]
        assert card.tolerances[0].height_tolerance is None
        assert card.tolerances[0].width_tolerance is None

    def test_update_sets_then_clearing_both_removes_row(self, db_session):
        project, _ = _project_with_door(db_session, "MD")
        tolerance_service.update_card(
            db_session,
            project.id,
            [ToleranceInput(door_type="MD", height_tolerance=5, width_tolerance=3)],
        )
        assert tolerance_service.tolerances_map(db_session, project.id) == {"MD": (5.0, 3.0)}

        tolerance_service.update_card(
            db_session,
            project.id,
            [ToleranceInput(door_type="MD", height_tolerance=None, width_tolerance=None)],
        )
        assert tolerance_service.tolerances_map(db_session, project.id) == {}


class TestMeasurementDeduction:
    def test_height_and_width_deducted_independently(self, db_session):
        project, door = _project_with_door(db_session, "MD")
        tolerance_service.update_card(
            db_session,
            project.id,
            [ToleranceInput(door_type="MD", height_tolerance=5, width_tolerance=3)],
        )
        item = item_service.update_measurements(
            db_session, DOOR, door.id, DoorMeasurementUpdate(height=2000, width=900)
        )
        assert item.height == 1995.0
        assert item.width == 897.0
        # The applied tolerance is recorded, so the raw value is reconstructable.
        assert item.height_tolerance == 5.0
        assert item.width_tolerance == 3.0
        assert item.height + item.height_tolerance == 2000.0

    def test_no_tolerance_stores_the_raw_value(self, db_session):
        _, door = _project_with_door(db_session, "MD")
        item = item_service.update_measurements(
            db_session, DOOR, door.id, DoorMeasurementUpdate(height=2000, width=900)
        )
        assert item.height == 2000.0 and item.width == 900.0
        assert item.height_tolerance == 0.0 and item.width_tolerance == 0.0
