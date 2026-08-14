"""Splitting one project between several contractors, floor-wise and flat-wise.

Two things are under test. **Resolution**: an item's contractor is the
narrowest assignment covering it (flat, then floor, then the project default).
**Freezing**: when work changes hands the outgoing contractor keeps what they
earned, the incoming one starts from there, and the project total is neither
double-counted nor lost.
"""

import pytest

from app.core.exceptions import ConflictError, DomainError, NotFoundError
from app.domain.assignment import (
    ContractorEarning,
    ItemHolding,
    handover_increment,
    holder_of,
    project_earnings,
)
from app.domain.enums import AssignmentScope, ItemKind
from app.models import Contractor, Door, Flat, Floor, Project
from app.schemas.assignment import AssignmentInput
from app.schemas.rate import RateInput
from app.services import (
    assignment_service,
    payment_service,
    payout_service,
    production_service,
    project_service,
    rate_service,
)

# One fully-fitted, handed-over door earns 90% (retention is the last 10%).
FULL_FIT = {
    "door_fitting": True,
    "screw_hardware": True,
    "lock_fitting": True,
    "other_hardware": True,
    "checking_handover": True,
}
# Door fitting (35%) + screw hardware (15%) = 50%.
HALF_FIT = {"door_fitting": True, "screw_hardware": True}

RATE = 100_000  # Rs. 1,000.00 per door


def _project(db, *, floors=2, flats_per_floor=1, doors_per_flat=1) -> Project:
    project = Project(name="Kairos")
    db.add(project)
    db.flush()
    for f in range(1, floors + 1):
        floor = Floor(project_id=project.id, floor_number=str(f))
        db.add(floor)
        db.flush()
        for n in range(1, flats_per_floor + 1):
            flat = Flat(floor_id=floor.id, flat_number=f"{f}0{n}")
            db.add(flat)
            db.flush()
            for _ in range(doors_per_flat):
                db.add(Door(flat_id=flat.id, door_type="MD"))
    db.commit()
    return project


def _contractor(db, name: str) -> Contractor:
    contractor = Contractor(name=name)
    db.add(contractor)
    db.commit()
    return contractor


def _rate(db, project, price=RATE, contractor_id=None):
    rate_service.update_card(
        db,
        project.id,
        [RateInput(item_kind="door", type_code="MD", price_paise=price)],
        contractor_id,
    )


def _doors(db, project) -> list[Door]:
    return list(
        db.query(Door)
        .join(Flat, Door.flat_id == Flat.id)
        .join(Floor, Flat.floor_id == Floor.id)
        .filter(Floor.project_id == project.id)
        .order_by(Door.id)
    )


def _fit(db, door: Door, **fields):
    for key, value in fields.items():
        setattr(door, key, value)
    db.commit()


def _earned(db, project, contractor) -> int:
    split = payout_service.project_earnings_split(db, project.id)
    entry = split.by_contractor.get(contractor.id)
    return entry.total_paise if entry else 0


def _assign(db, project, scope, contractor, *, floor_id=None, flat_id=None, capture=True):
    return assignment_service.reconcile(
        db,
        project.id,
        [
            AssignmentInput(
                scope=scope,
                floor_id=floor_id,
                flat_id=flat_id,
                contractor_id=contractor.id if contractor else None,
            )
        ],
        capture_handover=capture,
    )


class TestResolution:
    """The narrowest assignment wins — flat over floor over project."""

    def test_narrowest_assignment_wins(self):
        assert holder_of(1, 2, 3) == 1
        assert holder_of(None, 2, 3) == 2
        assert holder_of(None, None, 3) == 3
        assert holder_of(None, None, None) is None

    def test_zero_is_not_treated_as_unset(self):
        # Ids are positive in practice, but the resolution must not depend on
        # truthiness — a falsy id is still an assignment.
        assert holder_of(0, 2, 3) == 0

    def test_floor_override_splits_a_project(self, db_session):
        project = _project(db_session, floors=2)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)

        floors = sorted(project.floors, key=lambda f: f.id)
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floors[1].id)

        rows = payout_service.project_item_breakdown(db_session, project.id)
        by_floor = {row.floor_number: row.contractor_id for row in rows}
        assert by_floor == {"1": a.id, "2": b.id}

    def test_flat_override_beats_its_floor(self, db_session):
        project = _project(db_session, floors=1, flats_per_floor=2)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        floor = project.floors[0]
        _assign(db_session, project, AssignmentScope.FLOOR, a, floor_id=floor.id)
        flat = sorted(floor.flats, key=lambda f: f.id)[1]
        _assign(db_session, project, AssignmentScope.FLAT, b, flat_id=flat.id)

        rows = payout_service.project_item_breakdown(db_session, project.id)
        assert {r.flat_number: r.contractor_id for r in rows} == {"101": a.id, "102": b.id}

    def test_clearing_an_override_falls_back_to_the_project(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floor = project.floors[0]
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id)
        _assign(db_session, project, AssignmentScope.FLOOR, None, floor_id=floor.id)

        rows = payout_service.project_item_breakdown(db_session, project.id)
        assert {r.contractor_id for r in rows} == {a.id}


class TestHandoverArithmetic:
    """The pure credit maths, independent of the database."""

    def test_increment_is_what_is_not_already_frozen(self):
        assert handover_increment(50_000, 0) == 50_000
        assert handover_increment(50_000, 20_000) == 30_000

    def test_increment_never_goes_negative(self):
        # A checklist tick was undone after the credit was written.
        assert handover_increment(10_000, 25_000) == 0

    def test_current_holder_earns_only_beyond_the_credit(self):
        holding = ItemHolding(
            item_kind=ItemKind.DOOR,
            item_id=1,
            contractor_id=7,
            live_earned_paise=90_000,
            credited_paise=50_000,
        )
        assert holding.current_earned_paise == 40_000

    def test_holder_earns_nothing_when_value_dropped_below_the_credit(self):
        holding = ItemHolding(
            item_kind=ItemKind.DOOR,
            item_id=1,
            contractor_id=7,
            live_earned_paise=30_000,
            credited_paise=50_000,
        )
        assert holding.current_earned_paise == 0

    def test_split_between_past_and_present_holder(self):
        holdings = [
            ItemHolding(ItemKind.DOOR, 1, contractor_id=2, live_earned_paise=90_000,
                        credited_paise=50_000),
        ]
        result = project_earnings(holdings, [(1, 50_000)])
        assert result.by_contractor[1] == ContractorEarning(1, current_paise=0,
                                                            credited_paise=50_000)
        assert result.by_contractor[2] == ContractorEarning(2, current_paise=40_000,
                                                            credited_paise=0)
        # Nothing invented, nothing lost.
        assert result.total_paise == 90_000

    def test_unassigned_work_is_surfaced_not_hidden(self):
        holdings = [
            ItemHolding(ItemKind.DOOR, 1, contractor_id=None, live_earned_paise=30_000,
                        credited_paise=0),
        ]
        result = project_earnings(holdings, [])
        assert result.by_contractor == {}
        assert result.unassigned_paise == 30_000
        assert result.total_paise == 30_000


class TestHandoverCapture:
    """The end-to-end case the feature exists for: a contractor leaves
    half-way and someone else finishes the job."""

    def test_reassignment_freezes_the_outgoing_contractors_earnings(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)

        door = _doors(db_session, project)[0]
        _fit(db_session, door, **HALF_FIT)  # 50% -> Rs. 500.00
        assert _earned(db_session, project, a) == 50_000

        floor = project.floors[0]
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id)

        # A keeps what they built; B has done nothing yet.
        assert _earned(db_session, project, a) == 50_000
        assert _earned(db_session, project, b) == 0

    def test_incoming_contractor_earns_only_the_remainder(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)

        door = _doors(db_session, project)[0]
        _fit(db_session, door, **HALF_FIT)
        floor = project.floors[0]
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id)

        _fit(db_session, door, **FULL_FIT)  # now 90%
        assert _earned(db_session, project, a) == 50_000
        assert _earned(db_session, project, b) == 40_000
        # The project is charged once for the work, not twice.
        assert payout_service.project_earnings_split(db_session, project.id).total_paise == 90_000

    def test_project_total_is_unchanged_by_the_handover_itself(self, db_session):
        project = _project(db_session, floors=2)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        for door in _doors(db_session, project):
            _fit(db_session, door, **HALF_FIT)

        before = payout_service.project_earnings_split(db_session, project.id).total_paise
        floors = sorted(project.floors, key=lambda f: f.id)
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floors[1].id)
        after = payout_service.project_earnings_split(db_session, project.id).total_paise
        assert before == after == 100_000

    def test_repeated_handovers_accumulate(self, db_session):
        project = _project(db_session, floors=1)
        a = _contractor(db_session, "A")
        b = _contractor(db_session, "B")
        c = _contractor(db_session, "C")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floor = project.floors[0]
        door = _doors(db_session, project)[0]

        _fit(db_session, door, door_fitting=True)  # 35%
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id)
        _fit(db_session, door, **HALF_FIT)  # 50% total
        _assign(db_session, project, AssignmentScope.FLOOR, c, floor_id=floor.id)
        _fit(db_session, door, **FULL_FIT)  # 90% total

        assert _earned(db_session, project, a) == 35_000
        assert _earned(db_session, project, b) == 15_000
        assert _earned(db_session, project, c) == 40_000
        assert payout_service.project_earnings_split(db_session, project.id).total_paise == 90_000

    def test_handing_work_back_keeps_both_shares(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floor = project.floors[0]
        door = _doors(db_session, project)[0]

        _fit(db_session, door, door_fitting=True)  # 35% by A
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id)
        _fit(db_session, door, **HALF_FIT)  # 50% total, so B added 15%
        _assign(db_session, project, AssignmentScope.FLOOR, a, floor_id=floor.id)
        _fit(db_session, door, **FULL_FIT)  # 90% total, A adds the last 40%

        assert _earned(db_session, project, a) == 75_000  # 35% frozen + 40% live
        assert _earned(db_session, project, b) == 15_000

    def test_capture_can_be_skipped_to_fix_a_mistaken_assignment(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        _fit(db_session, _doors(db_session, project)[0], **HALF_FIT)

        floor = project.floors[0]
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id, capture=False)

        assert _earned(db_session, project, a) == 0
        assert _earned(db_session, project, b) == 50_000

    def test_unassigning_still_freezes_what_was_earned(self, db_session):
        project = _project(db_session, floors=1)
        a = _contractor(db_session, "A")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        _fit(db_session, _doors(db_session, project)[0], **HALF_FIT)

        _assign(db_session, project, AssignmentScope.PROJECT, None)

        assert _earned(db_session, project, a) == 50_000

    def test_no_credit_is_written_when_nothing_was_earned(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floor = project.floors[0]
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id)

        assert assignment_service.read_handovers(db_session, project.id) == []

    def test_preview_reports_what_would_be_frozen_without_writing(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        _fit(db_session, _doors(db_session, project)[0], **HALF_FIT)

        floor = project.floors[0]
        frozen = assignment_service.preview(
            db_session,
            project.id,
            [AssignmentInput(scope=AssignmentScope.FLOOR, floor_id=floor.id,
                             contractor_id=b.id)],
        )
        assert frozen == 50_000
        # Nothing moved.
        assert _earned(db_session, project, a) == 50_000
        assert assignment_service.read_handovers(db_session, project.id) == []

    def test_history_records_who_handed_what_to_whom(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        _fit(db_session, _doors(db_session, project)[0], **HALF_FIT)
        floor = project.floors[0]
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id)

        history = assignment_service.read_handovers(db_session, project.id)
        assert len(history) == 1
        entry = history[0]
        assert entry.from_contractor_id == a.id
        assert entry.to_contractor_id == b.id
        assert entry.scope is AssignmentScope.FLOOR
        assert entry.scope_label == "Floor 1"
        assert entry.frozen_paise == 50_000
        assert entry.item_count == 1
        assert entry.credits[0].progress_pct == 50


class TestPerContractorRates:
    """Two contractors on one project, on their own negotiated terms."""

    def test_override_applies_only_to_its_contractor(self, db_session):
        project = _project(db_session, floors=2)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project, price=RATE)
        _rate(db_session, project, price=150_000, contractor_id=b.id)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floors = sorted(project.floors, key=lambda f: f.id)
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floors[1].id)

        for door in _doors(db_session, project):
            _fit(db_session, door, **FULL_FIT)  # 90% each

        assert _earned(db_session, project, a) == 90_000
        assert _earned(db_session, project, b) == 135_000

    def test_unpriced_types_fall_back_to_the_default_card(self, db_session):
        project = _project(db_session, floors=1)
        b = _contractor(db_session, "B")
        _rate(db_session, project, price=RATE)
        _assign(db_session, project, AssignmentScope.PROJECT, b)
        _fit(db_session, _doors(db_session, project)[0], **FULL_FIT)

        card = rate_service.read_card(db_session, project.id, b.id)
        row = next(r for r in card.rates if r.type_code == "MD")
        assert row.price_paise == RATE
        assert row.is_override is False
        assert _earned(db_session, project, b) == 90_000

    def test_card_marks_an_override_and_carries_the_default(self, db_session):
        project = _project(db_session, floors=1)
        b = _contractor(db_session, "B")
        _rate(db_session, project, price=RATE)
        _rate(db_session, project, price=150_000, contractor_id=b.id)

        card = rate_service.read_card(db_session, project.id, b.id)
        row = next(r for r in card.rates if r.type_code == "MD")
        assert row.is_override is True
        assert row.price_paise == 150_000
        assert row.default_price_paise == RATE

    def test_clearing_an_override_restores_the_default(self, db_session):
        project = _project(db_session, floors=1)
        b = _contractor(db_session, "B")
        _rate(db_session, project, price=RATE)
        _rate(db_session, project, price=150_000, contractor_id=b.id)
        rate_service.update_card(
            db_session,
            project.id,
            [RateInput(item_kind="door", type_code="MD", price_paise=None)],
            b.id,
        )

        card = rate_service.read_card(db_session, project.id, b.id)
        row = next(r for r in card.rates if r.type_code == "MD")
        assert row.is_override is False
        assert row.price_paise == RATE

    def test_an_override_cannot_change_whether_polish_is_needed(self, db_session):
        """Polish is a fact about the door, not a term of the contract."""
        project = _project(db_session, floors=1)
        b = _contractor(db_session, "B")
        rate_service.update_card(
            db_session,
            project.id,
            [RateInput(item_kind="door", type_code="MD", price_paise=RATE, has_polish=True,
                       polish_price_paise=20_000)],
        )
        rate_service.update_card(
            db_session,
            project.id,
            [RateInput(item_kind="door", type_code="MD", price_paise=RATE, has_polish=False,
                       polish_price_paise=30_000)],
            b.id,
        )

        card = rate_service.read_card(db_session, project.id, b.id)
        row = next(r for r in card.rates if r.type_code == "MD")
        assert row.has_polish is True           # inherited, not overridden away
        assert row.polish_price_paise == 30_000  # but their price applies

    def test_mixed_rates_report_no_single_card_price(self, db_session):
        project = _project(db_session, floors=2)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project, price=RATE)
        _rate(db_session, project, price=150_000, contractor_id=b.id)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floors = sorted(project.floors, key=lambda f: f.id)
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floors[1].id)

        payout = payout_service.project_payout(db_session, project.id)
        line = next(line for line in payout.lines if line.type_code == "MD")
        assert line.rate_paise is None
        assert line.item_count == 2

        # Narrowed to one contractor there is no ambiguity.
        own = payout_service.project_payout(db_session, project.id, b.id)
        assert next(x for x in own.lines if x.type_code == "MD").rate_paise == 150_000


class TestPaymentsAcrossContractors:
    def test_a_contractor_on_any_scope_may_be_paid(self, db_session):
        project = _project(db_session, floors=2)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floors = sorted(project.floors, key=lambda f: f.id)
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floors[1].id)

        payment = payment_service.record(
            db_session, contractor_id=b.id, project_id=project.id,
            amount_paise=10_000, paid_on=None, note=None,
        )
        assert payment.id is not None

    def test_a_stranger_cannot_be_paid_on_the_project(self, db_session):
        project = _project(db_session, floors=1)
        a = _contractor(db_session, "A")
        stranger = _contractor(db_session, "Stranger")
        _assign(db_session, project, AssignmentScope.PROJECT, a)

        with pytest.raises(DomainError):
            payment_service.record(
                db_session, contractor_id=stranger.id, project_id=project.id,
                amount_paise=10_000, paid_on=None, note=None,
            )

    def test_a_departed_contractor_can_still_be_settled(self, db_session):
        """They hold no scope any more, but they are still owed for what they
        built — the exact case a roster based on live assignments would break."""
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        _fit(db_session, _doors(db_session, project)[0], **HALF_FIT)
        _assign(db_session, project, AssignmentScope.PROJECT, b)

        payment = payment_service.record(
            db_session, contractor_id=a.id, project_id=project.id,
            amount_paise=50_000, paid_on=None, note="final settlement",
        )
        assert payment.id is not None
        payout = payout_service.contractor_payout(db_session, a)
        assert payout.total_paise == 50_000
        assert payout.balance_paise == 0
        assert payout.projects[0].scope_label == "Handed over"

    def test_payment_view_has_a_section_per_contractor(self, db_session):
        project = _project(db_session, floors=2)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floors = sorted(project.floors, key=lambda f: f.id)
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floors[1].id)
        for door in _doors(db_session, project):
            _fit(db_session, door, **FULL_FIT)

        view = payout_service.project_payment_view(db_session, project)
        sections = {s.contractor_id: s for s in view.contractors}
        assert set(sections) == {a.id, b.id}
        assert sections[a.id].earned_paise == 90_000
        assert sections[b.id].earned_paise == 90_000
        assert view.earned_paise == 180_000


class TestRetentionIsPerContractor:
    def test_release_can_be_scoped_to_one_contractor(self, db_session):
        project = _project(db_session, floors=2)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        floors = sorted(project.floors, key=lambda f: f.id)
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floors[1].id)
        for door in _doors(db_session, project):
            _fit(db_session, door, **FULL_FIT)

        released = production_service.release_retention(db_session, project.id, a.id)
        assert released == 1
        assert _earned(db_session, project, a) == 100_000
        assert _earned(db_session, project, b) == 90_000


class TestContractorDeletion:
    def test_blocked_by_a_floor_scoped_assignment(self, db_session):
        project = _project(db_session, floors=1)
        b = _contractor(db_session, "B")
        floor = project.floors[0]
        _assign(db_session, project, AssignmentScope.FLOOR, b, floor_id=floor.id)

        with pytest.raises(ConflictError):
            project_service.delete_contractor(db_session, b)

    def test_blocked_by_frozen_earnings_after_they_left(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        _rate(db_session, project)
        _assign(db_session, project, AssignmentScope.PROJECT, a)
        _fit(db_session, _doors(db_session, project)[0], **HALF_FIT)
        _assign(db_session, project, AssignmentScope.PROJECT, b)

        with pytest.raises(ConflictError) as exc:
            project_service.delete_contractor(db_session, a)
        assert "frozen" in str(exc.value)

    def test_unattached_contractor_can_be_deleted(self, db_session):
        contractor = _contractor(db_session, "Nobody")
        project_service.delete_contractor(db_session, contractor)


class TestValidation:
    def test_a_floor_from_another_project_is_rejected(self, db_session):
        one = _project(db_session, floors=1)
        other = _project(db_session, floors=1)
        b = _contractor(db_session, "B")

        with pytest.raises(NotFoundError):
            _assign(db_session, one, AssignmentScope.FLOOR, b,
                    floor_id=other.floors[0].id)

    def test_the_same_floor_cannot_be_assigned_twice_in_one_request(self, db_session):
        project = _project(db_session, floors=1)
        a, b = _contractor(db_session, "A"), _contractor(db_session, "B")
        floor = project.floors[0]

        with pytest.raises(DomainError):
            assignment_service.reconcile(
                db_session,
                project.id,
                [
                    AssignmentInput(scope=AssignmentScope.FLOOR, floor_id=floor.id,
                                    contractor_id=a.id),
                    AssignmentInput(scope=AssignmentScope.FLOOR, floor_id=floor.id,
                                    contractor_id=b.id),
                ],
            )

    def test_a_floor_assignment_needs_a_floor(self, db_session):
        project = _project(db_session, floors=1)
        a = _contractor(db_session, "A")

        with pytest.raises(DomainError):
            assignment_service.reconcile(
                db_session,
                project.id,
                [AssignmentInput(scope=AssignmentScope.FLOOR, contractor_id=a.id)],
            )
