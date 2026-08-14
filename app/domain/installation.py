"""Installation sub-task weights and the status state machine.

Single source of truth. Previously these rules were duplicated across comments in
models.py, two near-identical endpoint bodies, and again in the React frontend.
The frontend now reads `progress_pct` off the API and the labels off /meta.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

from app.domain.enums import ItemKind, ItemStage, ItemStatus, Phase

Group = Literal["phase1", "phase2"]

# Completing every phase-1 task means the item is physically installed (80%).
# Phase-2 tasks are the post-installation checks that take it to 100%.
PHASE1_TOTAL = 80


@dataclass(frozen=True)
class SubTask:
    field: str
    label: str
    weight: int
    group: Group
    # A retention step still carries payout weight but is NOT part of installation
    # on site — it is released later through the payment flow, not the checklist.
    retention: bool = False


DOOR_SUBTASKS: tuple[SubTask, ...] = (
    SubTask("door_fitting", "Door Fitting", 35, "phase1"),
    SubTask("screw_hardware", "Screw & Hardware", 15, "phase1"),
    SubTask("lock_fitting", "Lock Fitting", 15, "phase1"),
    SubTask("other_hardware", "Other Hardware", 15, "phase1"),
    SubTask("checking_handover", "Checking & Handover", 10, "phase2"),
    SubTask("balance_6m", "Balance After 6 Month", 10, "phase2", retention=True),
)

FRAME_SUBTASKS: tuple[SubTask, ...] = (
    SubTask("jam_1st", "1st Jam", 30, "phase1"),
    SubTask("jam_2nd", "2nd Jam", 40, "phase1"),
    SubTask("gasket_machine", 'Gasket & 45" Machine', 10, "phase1"),
    SubTask("checking_handover", "Checking & Handover", 10, "phase2"),
    SubTask("balance_6m", "Balance After 6 Month", 10, "phase2", retention=True),
)

# Fields that gate on-site completion. Retention (balance after 6 month) is
# excluded: it is a payout holdback, not installation work.
HANDOVER_FIELD = "checking_handover"

SUBTASKS_BY_KIND: dict[ItemKind, tuple[SubTask, ...]] = {
    ItemKind.DOOR: DOOR_SUBTASKS,
    ItemKind.FRAME: FRAME_SUBTASKS,
}

for _kind, _tasks in SUBTASKS_BY_KIND.items():
    assert sum(t.weight for t in _tasks) == 100, f"{_kind} weights must total 100"
    assert (
        sum(t.weight for t in _tasks if t.group == "phase1") == PHASE1_TOTAL
    ), f"{_kind} phase-1 weights must total {PHASE1_TOTAL}"

# Polish is a door-only add-on, tracked and paid independently of the base door
# rate — see domain.payout.DoorAddon. It is NOT part of DOOR_SUBTASKS/
# SUBTASKS_BY_KIND: it only applies to doors whose rate-card type has polish
# enabled, so it cannot live in the global per-kind table (that table's weights
# apply to every door of that kind, unconditionally). Its own 80% is the three
# coats below; its handover (10%) and retention (10%) piggyback on the door's
# own `checking_handover`/`balance_6m` fields, since a door only has one
# physical handover moment — see polish_progress_pct.
POLISH_SUBTASKS: tuple[SubTask, ...] = (
    SubTask("polish_filler_coat", "Filler Coat", 20, "phase1"),
    SubTask("polish_second_coat", "Second Coat", 20, "phase1"),
    SubTask("polish_final_coat", "Final Coat", 40, "phase1"),
)
assert (
    sum(t.weight for t in POLISH_SUBTASKS) == PHASE1_TOTAL
), f"polish phase-1 weights must total {PHASE1_TOTAL}"


def site_sheet_subtasks(kind: ItemKind) -> tuple[SubTask, ...]:
    """Every boolean column the offline site sheet carries for this kind.

    Doors get the polish coats appended to their own sub-tasks. The coats are
    conditional per door type (see rate_service.door_has_polish), but a
    spreadsheet column is per *sheet*, not per row — so the columns are always
    written and which types they actually apply to travels separately, on the
    site sheet's Standards worksheet. Writing a coat for a door whose type has
    no polish is harmless: the value is already False on both sides.
    """
    if kind is ItemKind.DOOR:
        return (*SUBTASKS_BY_KIND[kind], *POLISH_SUBTASKS)
    return SUBTASKS_BY_KIND[kind]


class SubTaskCarrier(Protocol):
    """Anything exposing the sub-task boolean fields (a Door or Frame ORM row)."""

    def __getattr__(self, name: str) -> object: ...


def _is_done(item: object, field: str) -> bool:
    return bool(getattr(item, field, False))


def progress_pct(item: object, kind: ItemKind) -> int:
    """Payout-weighted progress (fitting 80% + handover 10% + retention 10%).
    Drives contractor earnings and the payment statement — do not repurpose
    this for on-screen display; see `install_pct` for that."""
    return sum(t.weight for t in SUBTASKS_BY_KIND[kind] if _is_done(item, t.field))


def install_pct(item: object, kind: ItemKind) -> int:
    """On-screen installation completion: fitting steps only, scaled to 100.

    Reaches 100% the moment every phase-1 task is ticked, independent of
    handover — handover is its own lifecycle stage, not a hold on this number.
    """
    tasks = [t for t in SUBTASKS_BY_KIND[kind] if t.group == "phase1"]
    done = sum(t.weight for t in tasks if _is_done(item, t.field))
    return round(done / PHASE1_TOTAL * 100) if PHASE1_TOTAL else 0


def polish_progress_pct(item: object) -> int:
    """Payout-weighted progress for a door's polish add-on (own 80% for the
    three coats + 10% handover + 10% retention), reusing the door's own
    `checking_handover`/`balance_6m` fields — one physical handover per door
    releases both the base rate's and the polish add-on's handover/retention
    shares together. Only meaningful when the door's type has polish enabled;
    callers gate on that separately (see rate_service.door_has_polish)."""
    pct = sum(t.weight for t in POLISH_SUBTASKS if _is_done(item, t.field))
    if _is_done(item, HANDOVER_FIELD):
        pct += 10
    if _is_done(item, "balance_6m"):
        pct += 10
    return pct


def mortise_progress_pct(item: object) -> int:
    """Payout-weighted progress for a door's mortise-lock add-on: 80% earned
    the moment the existing `lock_fitting` step (DOOR_SUBTASKS' 3rd phase-1
    step) is ticked, then the same shared handover (10%) and retention (10%)
    as the base door and polish. No separate checklist — the lock is fitted as
    part of the existing Lock Fitting step, just paid for as an add-on line."""
    pct = 80 if _is_done(item, "lock_fitting") else 0
    if _is_done(item, HANDOVER_FIELD):
        pct += 10
    if _is_done(item, "balance_6m"):
        pct += 10
    return pct


def polish_handover_blocked(prospective: dict[str, bool]) -> bool:
    """True when, after applying `prospective` on top of current values, not
    all three polish coats will be done yet. `prospective` should map each
    POLISH_SUBTASKS field to its value after the pending update is applied
    (i.e. the incoming change if present, else the item's current value) —
    building that dict is the caller's job so this stays framework-free."""
    return not all(prospective.get(t.field, False) for t in POLISH_SUBTASKS)


def is_measured(item: object) -> bool:
    """A door counts as measured once both height and width are recorded (its
    opening side may stay blank). A frame counts as measured once both wall
    width and frame type are recorded (its height/width may stay blank).
    Door and Frame share no base model, so which columns the row actually has
    is what tells them apart."""
    if hasattr(item, "wall_width"):
        return (
            getattr(item, "wall_width", None) is not None
            and getattr(item, "frame_type", None) is not None
        )
    return getattr(item, "height", None) is not None and getattr(item, "width", None) is not None


# Once installation has begun (any status past Pending), the item is necessarily
# on site — this also covers rows created before the dispatch flow existed.
_DELIVERED_STATUSES = frozenset(
    {ItemStatus.DELIVERED, ItemStatus.IN_PROGRESS, ItemStatus.INSTALLED, ItemStatus.CHECKED_DONE}
)


def is_delivered(item: object) -> bool:
    """Whether the item has been dispatched/delivered, which is the precondition
    for installation. True once the dispatch import records a date, or once the
    item has already moved past Pending."""
    if getattr(item, "dispatched_on", None) is not None:
        return True
    return getattr(item, "status", None) in _DELIVERED_STATUSES


def is_replacement_pending(item: object) -> bool:
    """True while an ItemReplacement is open against this item (reported or
    approved, not yet closed) — see replacement_service, the only writer of
    this flag."""
    return bool(getattr(item, "replacement_pending", False))


def item_stage(item: object) -> ItemStage:
    """The single lifecycle bucket this item belongs in right now.

    Mutually exclusive with every other stage — an item is in exactly one.
    Reads the already-persisted `status`, which item_service keeps in sync via
    derive_status on every write, so this needs no kind-specific logic.

    NEEDS_REPLACEMENT outranks every other post-measurement stage: an opening
    with an open replacement is not usefully "not dispatched" or "awaiting
    handover" or "installed" — whatever the checklist and dispatch date say,
    the fact that matters most right now is that it is owed a unit. It cannot
    outrank MEASUREMENT, because nothing physical exists yet to damage or
    misfit at that point.
    """
    if getattr(item, "phase", None) == Phase.MEASUREMENT.value:
        return ItemStage.MEASUREMENT
    if is_replacement_pending(item):
        return ItemStage.NEEDS_REPLACEMENT
    if not is_delivered(item):
        return ItemStage.NOT_DISPATCHED
    status = getattr(item, "status", None)
    if status == ItemStatus.CHECKED_DONE:
        return ItemStage.COMPLETED
    if status == ItemStatus.INSTALLED:
        return ItemStage.HANDOVER
    return ItemStage.INSTALLATION


def derive_status(item: object, kind: ItemKind, current: str | None = None) -> ItemStatus:
    """Map sub-task completion onto a status.

    An item is `Installed` the moment every installation step is done — the work is
    finished, handover is not required. It becomes `Checked & Done` once handover is
    also ticked. Retention (`balance_6m`) is a payout holdback and never gates
    status. `current` is preserved when nothing is ticked, so a delivery recorded by
    the dispatch import is not clobbered by opening and closing the checklist.
    """
    tasks = SUBTASKS_BY_KIND[kind]
    phase1_done = all(_is_done(item, t.field) for t in tasks if t.group == "phase1")
    handover_done = _is_done(item, HANDOVER_FIELD)
    any_install_done = any(_is_done(item, t.field) for t in tasks if not t.retention)

    if phase1_done and handover_done:
        return ItemStatus.CHECKED_DONE
    if phase1_done:
        return ItemStatus.INSTALLED
    if any_install_done:
        return ItemStatus.IN_PROGRESS
    if current == ItemStatus.DELIVERED:
        return ItemStatus.DELIVERED
    return ItemStatus.PENDING
