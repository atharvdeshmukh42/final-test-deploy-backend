"""Who owns which item on a project, and what each contractor has earned.

A project can be split between several contractors — by floor, by flat, or
both — and work can change hands part-way through. Two rules cover it.

**Resolution.** Every door/frame inherits a contractor from the narrowest
assignment that covers it: its flat's, else its floor's, else the project's
default. `None` at every level means nobody is on the hook for it yet.

**Freezing.** `domain.payout` computes earnings live from the current
checklist, so if a half-finished flat were simply re-pointed at a new
contractor, every rupee the first one earned would move across with it. When
work changes hands the outgoing contractor's share is frozen as a credit
against that item, and the new holder only earns what accrues beyond it:

    current holder earns   max(0, live_earning − Σ credits on the item)
    past holder earns      Σ their own credits

Summed over one item that has changed hands N times, the two lines still add
up to the item's live value — the money is redistributed, never duplicated.

Pure: no SQLAlchemy, no FastAPI. `assignment_service` does the loading and the
writing; everything here is arithmetic.
"""

from dataclasses import dataclass

from app.domain.enums import ItemKind


def holder_of(
    flat_contractor_id: int | None,
    floor_contractor_id: int | None,
    project_contractor_id: int | None,
) -> int | None:
    """The contractor responsible for an item, narrowest assignment first.

    Written as an explicit None check rather than `a or b or c` so that the
    intent survives if ids ever stop being truthy positive integers.
    """
    for candidate in (flat_contractor_id, floor_contractor_id, project_contractor_id):
        if candidate is not None:
            return candidate
    return None


def handover_increment(live_earned_paise: int, already_credited_paise: int) -> int:
    """What to freeze for the outgoing contractor on one item.

    The *increment* beyond what is already frozen there, never a running total
    — that is what makes an item surviving several handovers sum correctly.
    Clamped at zero: a checklist tick can be undone, or the item may already
    be credited past its current value, and neither should hand back a
    negative.
    """
    return max(0, live_earned_paise - already_credited_paise)


@dataclass(frozen=True)
class ItemHolding:
    """One door/frame: who holds it now, what it is worth at today's progress
    under *that holder's* rate card, and how much of that value is already
    frozen to previous holders."""

    item_kind: ItemKind
    item_id: int
    # None when no assignment covers this item — the work is nobody's yet.
    contractor_id: int | None
    live_earned_paise: int
    credited_paise: int

    @property
    def current_earned_paise(self) -> int:
        """The part of this item's live value the current holder has earned."""
        return max(0, self.live_earned_paise - self.credited_paise)


@dataclass(frozen=True)
class ContractorEarning:
    """What one contractor has earned on one project, split by where it came
    from: work they still hold, and work they handed on but were credited for."""

    contractor_id: int
    current_paise: int
    credited_paise: int

    @property
    def total_paise(self) -> int:
        return self.current_paise + self.credited_paise


@dataclass(frozen=True)
class ProjectEarnings:
    """Every contractor's earnings on a project, plus whatever is stranded.

    `unassigned_paise` is progressed work no contractor covers — a floor added
    to the plan after the project was split, say. It is real earned value that
    nobody can be paid for yet, so it is surfaced rather than folded into a
    total where it would look accounted for.
    """

    by_contractor: dict[int, ContractorEarning]
    unassigned_paise: int

    @property
    def total_paise(self) -> int:
        return sum(e.total_paise for e in self.by_contractor.values()) + self.unassigned_paise


def project_earnings(
    holdings: list[ItemHolding],
    credits: list[tuple[int, int]],
) -> ProjectEarnings:
    """Split a project's live value across the contractors who built it.

    `credits` is every frozen line on the project as (contractor_id,
    earned_paise) — already netted into each holding's `credited_paise`, and
    passed separately here because that is what the *past* holder is owed.
    """
    current: dict[int, int] = {}
    unassigned = 0
    for holding in holdings:
        if holding.contractor_id is None:
            unassigned += holding.current_earned_paise
        else:
            current[holding.contractor_id] = (
                current.get(holding.contractor_id, 0) + holding.current_earned_paise
            )

    credited: dict[int, int] = {}
    for contractor_id, earned_paise in credits:
        credited[contractor_id] = credited.get(contractor_id, 0) + earned_paise

    return ProjectEarnings(
        by_contractor={
            contractor_id: ContractorEarning(
                contractor_id=contractor_id,
                current_paise=current.get(contractor_id, 0),
                credited_paise=credited.get(contractor_id, 0),
            )
            for contractor_id in sorted(current.keys() | credited.keys())
        },
        unassigned_paise=unassigned,
    )
