from typing import Literal

from app.domain.enums import ItemKind
from app.schemas.common import StrictModel
from app.schemas.payment import ContractorPaymentRead


class PayoutLine(StrictModel):
    item_kind: ItemKind
    type_code: str
    item_count: int
    # None when the project's contractors are on different rates for this type
    # — there is no single card price to show, so the UI reads it as "mixed".
    rate_paise: int | None
    # Includes mortise/polish add-ons; matches the payment total.
    earned_paise: int
    mortise_earned_paise: int = 0
    polish_earned_paise: int = 0


class UnratedType(StrictModel):
    item_kind: ItemKind
    type_code: str


class UnpricedAddon(StrictModel):
    """A door type with polish and/or mortise selected but no price set."""

    type_code: str
    missing_polish_price: bool
    missing_mortise_price: bool


class ProjectPayoutRead(StrictModel):
    project_id: int
    # Null = every item on the project, each priced under its own holder's
    # card; set = only that contractor's items.
    contractor_id: int | None = None
    total_paise: int
    lines: list[PayoutLine]
    # Kind-qualified (kind, type) combos that have progressed work but no rate.
    unrated: list[UnratedType]
    unpriced_addons: list[UnpricedAddon] = []


class ContractorProjectPayout(StrictModel):
    project_id: int
    project_name: str | None
    # earned = total_paise (payout by progress); paid = recorded payments;
    # balance = earned - paid (what is still owed).
    total_paise: int
    # The part of `total_paise` frozen at a handover rather than still accruing
    # — work this contractor no longer holds but was credited for.
    credited_paise: int = 0
    paid_paise: int
    balance_paise: int
    # Which part of the project this is, e.g. "Floors 1–4" or "Whole project".
    scope_label: str | None = None
    unrated_count: int


class ContractorPayoutRead(StrictModel):
    contractor_id: int
    total_paise: int
    paid_paise: int
    balance_paise: int
    projects: list[ContractorProjectPayout]


class FittingStatus(StrictModel):
    field: str
    label: str
    done: bool
    # Retention (balance after 6 month): a payout holdback, not a fitting step.
    retention: bool


class RevenueStream(StrictModel):
    """One of up to three parallel, independently-staged amounts a single door
    earns: its base rate, always; a mortise-lock add-on, when selected (earned
    at the existing Lock Fitting step); a polish add-on, when selected (earned
    across its own three coats). Each carries its own fitting/handover/
    retention breakdown so the payment view and PDF statement can show one
    door's three payout tracks side by side, not just a blended total."""

    stream: Literal["base", "mortise", "polish"]
    label: str
    progress_pct: int
    expected_paise: int | None
    earned_paise: int
    fittings: list[FittingStatus]


class ItemPayoutRow(StrictModel):
    id: int
    floor_number: str | None
    flat_number: str | None
    item_kind: ItemKind
    type_code: str | None
    opening_side: Literal["left", "right"] | None = None
    # Which contractor is on the hook for this item right now, resolved flat >
    # floor > project. Null when no assignment covers it.
    contractor_id: int | None = None
    contractor_name: str | None = None
    # Base installation progress/fitting checklist, unaffected by add-ons —
    # same value the floor view shows. See `streams` for polish/mortise
    # progress individually.
    progress_pct: int
    fittings: list[FittingStatus]
    # Full amount at 100% across every stream (base + mortise + polish; None
    # when even the base type is unpriced); earned = the sum actually accrued
    # so far across all streams — matches the payment total.
    expected_paise: int | None
    # What the CURRENT holder has earned: the item's live value less anything
    # already frozen to a previous contractor, never below zero.
    earned_paise: int
    # How much of this item's value is frozen to previous holders. Non-zero
    # only where the work has changed hands; explains an earned figure that
    # looks short against the progress bar.
    credited_paise: int = 0
    # Door-wise breakdown; always just [base] for frames. Note these are gross
    # (the item's own streams), so on a handed-over item they sum to more than
    # `earned_paise` — the difference is `credited_paise`.
    streams: list[RevenueStream] = []


class ContractorPaymentSection(StrictModel):
    """One contractor's slice of a project's payment page.

    A project split between several contractors has one of these per
    contractor, each with its own ledger — payments are always recorded
    against a specific contractor, never the project as a whole.
    """

    contractor_id: int
    contractor_name: str | None
    total_cost_paise: int
    earned_paise: int
    # The frozen part of `earned_paise` — see ContractorProjectPayout.
    credited_paise: int = 0
    paid_paise: int
    balance_paise: int
    item_count: int
    payments: list[ContractorPaymentRead]


class AccountsProjectSummary(StrictModel):
    """One row of the Accounts landing page: every project, at a glance.

    `pending_expense_count` is the Accounts queue signal — expenses awaiting
    their approval. Contractor payments have no pending state (recorded
    directly), so they don't appear here as a queue."""

    project_id: int
    project_name: str | None
    # One line for however many contractors are on the project, e.g.
    # "Sharma Interiors +2 more". Null when nobody is assigned.
    contractor_name: str | None
    contractor_count: int = 0
    pending_expense_count: int
    total_cost_paise: int
    earned_paise: int
    paid_paise: int
    total_expense_paise: int
    balance_paise: int


class ProjectPaymentView(StrictModel):
    """Everything the per-project payment page needs, in one payload.

    Project-wide totals first, then one section per contractor. On a project
    with a single contractor the two say the same thing, which is what keeps
    the page readable in the common case.
    """

    project_id: int
    project_name: str | None
    # The project-wide *default* contractor — who covers any floor/flat that
    # hasn't been assigned to someone else. See `contractors` for everyone.
    contractor_id: int | None
    contractor_name: str | None
    # The contractor's total contract value: the full payout of every rated
    # item at 100% (sum of expected_paise). Auto-derived from the rate card,
    # never entered by hand — unrelated to expenses.
    total_cost_paise: int
    earned_paise: int
    paid_paise: int
    balance_paise: int
    # Progressed work that no assignment covers, so nobody can be paid for it
    # yet. Included in `earned_paise`; surfaced separately so it can be chased
    # rather than sitting invisible inside a total.
    unassigned_earned_paise: int = 0
    contractors: list[ContractorPaymentSection] = []
    items: list[ItemPayoutRow]
    payments: list[ContractorPaymentRead]
