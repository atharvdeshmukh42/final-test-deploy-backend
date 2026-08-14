"""Per-project standard frame chart, and frame_style-driven measurements."""

from app.domain.enums import Phase
from app.models import Flat, Floor, Frame, Project
from app.schemas.item import FrameMeasurementUpdate
from app.schemas.standard_frame import StandardFrameInput
from app.services import item_service, standard_frame_service
from app.services.item_service import FRAME


def _project_with_frame(db, frame_type: str = "MB") -> tuple[Project, Frame]:
    project = Project(name="Standard Frame Tower")
    db.add(project)
    db.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number="101")
    db.add(flat)
    db.flush()
    frame = Frame(flat_id=flat.id, frame_type=frame_type, phase=Phase.MEASUREMENT, status="Pending")
    db.add(frame)
    db.commit()
    return project, frame


class TestStandardFrameCard:
    def test_lists_frame_types_present_unset(self, db_session):
        project, _ = _project_with_frame(db_session, "MB")
        card = standard_frame_service.read_card(db_session, project.id)
        assert [t.frame_type for t in card.standard_frames] == ["MB"]
        assert card.standard_frames[0].is_enabled is False
        assert card.standard_frames[0].wall_width is None

    def test_update_sets_then_clearing_both_removes_row(self, db_session):
        project, _ = _project_with_frame(db_session, "MB")
        standard_frame_service.update_card(
            db_session,
            project.id,
            [StandardFrameInput(frame_type="MB", is_enabled=True, wall_width=150)],
        )
        assert standard_frame_service.standard_frames_map(db_session, project.id) == {
            "MB": (True, 150.0)
        }

        standard_frame_service.update_card(
            db_session,
            project.id,
            [StandardFrameInput(frame_type="MB", is_enabled=False, wall_width=None)],
        )
        assert standard_frame_service.standard_frames_map(db_session, project.id) == {}

    def test_disabling_keeps_the_value(self, db_session):
        """Unchecking the enable box should not lose a previously-set width —
        only clearing both fields drops the row."""
        project, _ = _project_with_frame(db_session, "MB")
        standard_frame_service.update_card(
            db_session,
            project.id,
            [StandardFrameInput(frame_type="MB", is_enabled=True, wall_width=150)],
        )
        standard_frame_service.update_card(
            db_session,
            project.id,
            [StandardFrameInput(frame_type="MB", is_enabled=False, wall_width=150)],
        )
        assert standard_frame_service.standard_frames_map(db_session, project.id) == {
            "MB": (False, 150.0)
        }


class TestFrameStyleMeasurement:
    def test_frame_style_is_stored_alongside_wall_width(self, db_session):
        _, frame = _project_with_frame(db_session, "MB")
        item = item_service.update_measurements(
            db_session,
            FRAME,
            frame.id,
            FrameMeasurementUpdate(height=2000, width=900, wall_width=150, frame_style="standard"),
        )
        assert item.height == 2000.0
        assert item.wall_width == 150.0
        assert item.frame_style == "standard"

    def test_wall_to_wall_and_half_do_not_require_a_standard(self, db_session):
        _, frame = _project_with_frame(db_session, "GB")
        item = item_service.update_measurements(
            db_session,
            FRAME,
            frame.id,
            FrameMeasurementUpdate(height=2000, width=900, wall_width=230, frame_style="wall_to_wall"),
        )
        assert item.frame_style == "wall_to_wall"
        assert item.wall_width == 230.0
