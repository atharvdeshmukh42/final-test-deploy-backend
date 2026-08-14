"""Mortise lock catalog, rate-card polish/mortise add-ons, and the polish
handover gate — service-layer integration tests (real DB session, no HTTP)."""

from datetime import date

import pytest

from app.core.exceptions import ConflictError
from app.domain.enums import Phase
from app.models import Door, Flat, Floor, Project
from app.schemas.item import DoorInstallationUpdate, DoorMeasurementUpdate
from app.schemas.mortise_lock import MortiseLockTypeCreate, MortiseLockTypeUpdate
from app.schemas.rate import RateInput
from app.services import item_service, mortise_lock_service, rate_service
from app.services.item_service import DOOR


def _project_with_door(db, door_type: str = "MD") -> tuple[Project, Door]:
    project = Project(name="Lock Tower")
    db.add(project)
    db.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number="101")
    db.add(flat)
    db.flush()
    door = Door(
        flat_id=flat.id, door_type=door_type, phase=Phase.INSTALLATION,
        status="Delivered", dispatched_on=date(2026, 8, 1),
    )
    db.add(door)
    db.commit()
    return project, door


def _lock_type(db, project_id: int, name: str = "Standard") -> int:
    read = mortise_lock_service.create(
        db, project_id,
        MortiseLockTypeCreate(
            name=name, height_from_bottom=900, width_from_side=50,
            lock_height=180, lock_thickness=4, lock_width=60, lock_inner_thickness=45,
        ),
    )
    return read.id


class TestMortiseLockCatalog:
    def test_create_and_list(self, db_session):
        project, _ = _project_with_door(db_session)
        _lock_type(db_session, project.id, "Heavy Duty")
        rows = mortise_lock_service.list_for_project(db_session, project.id)
        assert [r.name for r in rows] == ["Heavy Duty"]

    def test_update_partial_fields(self, db_session):
        project, _ = _project_with_door(db_session)
        lock_id = _lock_type(db_session, project.id)
        updated = mortise_lock_service.update(
            db_session, project.id, lock_id, MortiseLockTypeUpdate(lock_height=200)
        )
        assert updated.lock_height == 200
        assert updated.height_from_bottom == 900  # untouched fields survive

    def test_delete_unused_succeeds(self, db_session):
        project, _ = _project_with_door(db_session)
        lock_id = _lock_type(db_session, project.id)
        mortise_lock_service.delete(db_session, project.id, lock_id)
        assert mortise_lock_service.list_for_project(db_session, project.id) == []

    def test_delete_in_use_is_blocked(self, db_session):
        project, _ = _project_with_door(db_session)
        lock_id = _lock_type(db_session, project.id)
        rate_service.update_card(
            db_session, project.id,
            [RateInput(item_kind="door", type_code="MD", price_paise=50_000,
                       mortise_lock_type_id=lock_id, mortise_price_paise=5_000)],
        )
        with pytest.raises(ConflictError):
            mortise_lock_service.delete(db_session, project.id, lock_id)
        # Still there afterwards — nothing silently lost.
        assert len(mortise_lock_service.list_for_project(db_session, project.id)) == 1


class TestRateCardAddons:
    def test_door_polish_and_mortise_round_trip(self, db_session):
        project, _ = _project_with_door(db_session)
        lock_id = _lock_type(db_session, project.id, "Heavy Duty")
        rate_service.update_card(
            db_session, project.id,
            [RateInput(
                item_kind="door", type_code="MD", price_paise=50_000,
                has_polish=True, polish_price_paise=8_000,
                mortise_lock_type_id=lock_id, mortise_price_paise=6_000,
            )],
        )
        card = rate_service.read_card(db_session, project.id)
        row = next(r for r in card.rates if r.type_code == "MD")
        assert row.has_polish is True
        assert row.polish_price_paise == 8_000
        assert row.mortise_lock_type_id == lock_id
        assert row.mortise_lock_type_name == "Heavy Duty"
        assert row.mortise_price_paise == 6_000

    def test_frame_addons_are_forced_off_regardless_of_input(self, db_session):
        project, _ = _project_with_door(db_session)
        lock_id = _lock_type(db_session, project.id)
        rate_service.update_card(
            db_session, project.id,
            [RateInput(
                item_kind="frame", type_code="GT", price_paise=30_000,
                has_polish=True, polish_price_paise=1_000,
                mortise_lock_type_id=lock_id, mortise_price_paise=1_000,
            )],
        )
        card = rate_service.read_card(db_session, project.id)
        row = next(r for r in card.rates if r.type_code == "GT")
        assert row.has_polish is False
        assert row.polish_price_paise is None
        assert row.mortise_lock_type_id is None
        assert row.mortise_price_paise is None

    def test_door_has_polish_helper(self, db_session):
        project, _ = _project_with_door(db_session)
        assert rate_service.door_has_polish(db_session, project.id, "MD") is False
        rate_service.update_card(
            db_session, project.id,
            [RateInput(item_kind="door", type_code="MD", price_paise=50_000, has_polish=True)],
        )
        assert rate_service.door_has_polish(db_session, project.id, "MD") is True

    def test_door_addons_map(self, db_session):
        project, _ = _project_with_door(db_session)
        lock_id = _lock_type(db_session, project.id)
        rate_service.update_card(
            db_session, project.id,
            [RateInput(
                item_kind="door", type_code="MD", price_paise=50_000,
                has_polish=True, polish_price_paise=8_000,
                mortise_lock_type_id=lock_id, mortise_price_paise=6_000,
            )],
        )
        addons = rate_service.door_addons_map(db_session, project.id)
        addon = addons["MD"]
        assert addon.has_polish is True and addon.polish_price_paise == 8_000
        assert addon.has_mortise is True and addon.mortise_price_paise == 6_000


class TestPolishHandoverGate:
    def test_handover_blocked_when_polish_selected_and_coats_incomplete(self, db_session):
        project, door = _project_with_door(db_session)
        rate_service.update_card(
            db_session, project.id,
            [RateInput(item_kind="door", type_code="MD", price_paise=50_000,
                       has_polish=True, polish_price_paise=8_000)],
        )
        with pytest.raises(ConflictError):
            item_service.update_installation(
                db_session, DOOR, door.id, DoorInstallationUpdate(checking_handover=True)
            )

    def test_handover_allowed_once_all_three_coats_are_set_in_the_same_request(self, db_session):
        project, door = _project_with_door(db_session)
        rate_service.update_card(
            db_session, project.id,
            [RateInput(item_kind="door", type_code="MD", price_paise=50_000,
                       has_polish=True, polish_price_paise=8_000)],
        )
        item = item_service.update_installation(
            db_session, DOOR, door.id,
            DoorInstallationUpdate(
                polish_filler_coat=True, polish_second_coat=True, polish_final_coat=True,
                checking_handover=True,
            ),
        )
        assert item.checking_handover is True

    def test_handover_allowed_when_coats_were_already_done_earlier(self, db_session):
        project, door = _project_with_door(db_session)
        rate_service.update_card(
            db_session, project.id,
            [RateInput(item_kind="door", type_code="MD", price_paise=50_000,
                       has_polish=True, polish_price_paise=8_000)],
        )
        item_service.update_installation(
            db_session, DOOR, door.id,
            DoorInstallationUpdate(
                polish_filler_coat=True, polish_second_coat=True, polish_final_coat=True,
            ),
        )
        item = item_service.update_installation(
            db_session, DOOR, door.id, DoorInstallationUpdate(checking_handover=True)
        )
        assert item.checking_handover is True

    def test_handover_unaffected_when_polish_not_selected(self, db_session):
        _, door = _project_with_door(db_session)  # no rate card set at all
        item = item_service.update_installation(
            db_session, DOOR, door.id, DoorInstallationUpdate(checking_handover=True)
        )
        assert item.checking_handover is True


class TestOpeningSideMeasurement:
    def test_opening_side_is_persisted(self, db_session):
        _, door = _project_with_door(db_session)
        door.phase = Phase.MEASUREMENT
        db_session.commit()
        item = item_service.update_measurements(
            db_session, DOOR, door.id,
            DoorMeasurementUpdate(height=2000, width=900, opening_side="left"),
        )
        assert item.opening_side == "left"
