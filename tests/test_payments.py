"""Simplified installation status, the contractor payment ledger, retention
release, and PDF statement generation."""

from types import SimpleNamespace

from app.domain.enums import ItemKind, ItemStatus
from app.domain.installation import derive_status
from app.models import Contractor, Door, Flat, Floor, Project
from app.reports import contractor_statement
from app.schemas.rate import RateInput
from app.services import payment_service, payout_service, production_service, rate_service

_DOOR_FIELDS = (
    "door_fitting", "screw_hardware", "lock_fitting", "other_hardware",
    "checking_handover", "balance_6m",
)


def _door_state(**done) -> SimpleNamespace:
    fields = dict.fromkeys(_DOOR_FIELDS, False)
    fields.update(done)
    return SimpleNamespace(**fields)


class TestInstallationStatus:
    def test_installed_once_install_done_even_without_handover(self):
        d = _door_state(
            door_fitting=True, screw_hardware=True, lock_fitting=True, other_hardware=True
        )
        assert derive_status(d, ItemKind.DOOR) == ItemStatus.INSTALLED

    def test_done_on_install_plus_handover_without_retention(self):
        d = _door_state(
            door_fitting=True, screw_hardware=True, lock_fitting=True,
            other_hardware=True, checking_handover=True,
        )
        # balance_6m (retention) stays False and is not required for completion.
        assert d.balance_6m is False
        assert derive_status(d, ItemKind.DOOR) == ItemStatus.CHECKED_DONE


def _setup(db) -> tuple[Contractor, Project, Door]:
    contractor = Contractor(name="Ravi Traders")
    db.add(contractor)
    db.flush()
    project = Project(name="Kairos", contractor_id=contractor.id)
    db.add(project)
    db.flush()
    floor = Floor(project_id=project.id, floor_number="1")
    db.add(floor)
    db.flush()
    flat = Flat(floor_id=floor.id, flat_number="101")
    db.add(flat)
    db.flush()
    # MD door installed + handed over → 90% (retention 10% not yet released).
    door = Door(
        flat_id=flat.id, door_type="MD", status="Checked & Done",
        door_fitting=True, screw_hardware=True, lock_fitting=True,
        other_hardware=True, checking_handover=True,
    )
    db.add(door)
    db.commit()
    rate_service.update_card(
        db, project.id, [RateInput(item_kind="door", type_code="MD", price_paise=100000)]
    )
    return contractor, project, door


class TestPaymentsLedger:
    def test_earned_paid_balance(self, db_session):
        contractor, project, _ = _setup(db_session)
        payout = payout_service.contractor_payout(db_session, contractor)
        assert payout.total_paise == 90000  # 90% of 100000
        assert payout.paid_paise == 0
        assert payout.balance_paise == 90000

        payment_service.record(
            db_session, contractor_id=contractor.id, project_id=project.id,
            amount_paise=50000, paid_on=None, note="advance",
        )
        payout = payout_service.contractor_payout(db_session, contractor)
        assert payout.paid_paise == 50000
        assert payout.balance_paise == 40000
        assert payout.projects[0].balance_paise == 40000
        assert len(payment_service.history_for(db_session, contractor.id)) == 1

    def test_delete_payment(self, db_session):
        contractor, project, _ = _setup(db_session)
        p = payment_service.record(
            db_session, contractor_id=contractor.id, project_id=project.id,
            amount_paise=50000, paid_on=None, note=None,
        )
        payment_service.delete(db_session, contractor.id, p.id)
        assert payment_service.history_for(db_session, contractor.id) == []


class TestRetentionRelease:
    def test_release_adds_the_final_ten_percent(self, db_session):
        contractor, project, _ = _setup(db_session)
        assert payout_service.contractor_payout(db_session, contractor).total_paise == 90000
        released = production_service.release_retention(db_session, project.id)
        assert released == 1
        assert payout_service.contractor_payout(db_session, contractor).total_paise == 100000


class TestStatementPdf:
    def test_contractor_statement_is_a_pdf(self, db_session):
        contractor, project, _ = _setup(db_session)
        payout = payout_service.contractor_payout(db_session, contractor)
        payments = payment_service.history_for(db_session, contractor.id)
        pdf = contractor_statement(contractor, payout, payments)
        assert pdf[:5] == b"%PDF-"


class TestProjectPaymentView:
    def test_breakdown_has_rated_items_with_fittings_and_earned(self, db_session):
        contractor, project, _ = _setup(db_session)
        view = payout_service.project_payment_view(db_session, project)
        assert view.contractor_name == contractor.name
        assert view.earned_paise == 90000 and view.balance_paise == 90000
        assert len(view.items) == 1  # only the rated MD door
        row = view.items[0]
        assert row.floor_number == "1" and row.flat_number == "101"
        assert row.type_code == "MD" and row.item_kind.value == "door"
        assert row.expected_paise == 100000 and row.earned_paise == 90000
        # Every sub-task is exposed as a fitting; balance_6m is flagged retention.
        assert len(row.fittings) == 6
        assert next(f for f in row.fittings if f.field == "balance_6m").retention is True
        assert next(f for f in row.fittings if f.field == "door_fitting").done is True

    def test_detailed_project_statement_is_a_pdf(self, db_session):
        _, project, _ = _setup(db_session)
        from app.reports import project_statement

        pdf = project_statement(payout_service.project_payment_view(db_session, project))
        assert pdf[:5] == b"%PDF-"
