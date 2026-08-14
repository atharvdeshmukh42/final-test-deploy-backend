from enum import StrEnum


class Phase(StrEnum):
    """Values match the strings already stored in the production database."""

    MEASUREMENT = "Measurement"
    PRODUCTION = "Production"
    INSTALLATION = "Installation"


class ItemStatus(StrEnum):
    PENDING = "Pending"
    IN_PROGRESS = "In Progress"
    DELIVERED = "Delivered"
    INSTALLED = "Installed"
    CHECKED_DONE = "Checked & Done"


class ItemKind(StrEnum):
    DOOR = "door"
    FRAME = "frame"


class StoreItemKind(StrEnum):
    """Material is tracked per door/frame via utilization; consumable is sent
    and used in bulk and is never tied to a per-unit quantity."""

    MATERIAL = "material"
    CONSUMABLE = "consumable"


class ReviewStatus(StrEnum):
    """A site-staff-submitted request (expense, payment, or material), verified
    by a reviewer before it counts toward the project's ledger. Shared by
    ProjectExpense, ContractorPayment and StoreRequest — same shape, three
    domains."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ProjectStatus(StrEnum):
    """A project's lifecycle state, set by admin/supervisor. Active projects are
    the default everywhere (project list, Store and Accounts landing pages);
    Completed ones are hidden by default but never deleted."""

    ACTIVE = "active"
    COMPLETED = "completed"


class AssignmentScope(StrEnum):
    """How much of a project one contractor assignment covers.

    Ranked narrowest-first: a flat's contractor beats its floor's, which beats
    the project's default. See domain.assignment.holder_of.
    """

    PROJECT = "project"
    FLOOR = "floor"
    FLAT = "flat"


class AccessLevel(StrEnum):
    """How much of a project tool a user can use — see access_service. Ranked
    None < View < Edit."""

    NONE = "none"
    VIEW = "view"
    EDIT = "edit"


class Role(StrEnum):
    ADMIN = "admin"
    SUPERVISOR = "supervisor"
    SITE_STAFF = "site_staff"
    STORE = "store"
    ACCOUNTS = "accounts"


class ItemStage(StrEnum):
    """The six mutually-exclusive lifecycle stages shown in the UI.

    Finer-grained than Phase/ItemStatus: Phase tracks measurement -> production
    -> installation, and ItemStatus tracks the sub-task state machine, but
    neither alone answers "which single bucket does this item belong in right
    now" the way the UI needs. See domain.installation.item_stage.

    NEEDS_REPLACEMENT outranks every other stage: an opening waiting for a new
    door is not "installed" whatever its checklist says. It is the one stage
    that reads a stored flag (`replacement_pending`) rather than being derived
    purely from phase/status — see ItemReplacement.
    """

    MEASUREMENT = "measurement"
    NOT_DISPATCHED = "not_dispatched"
    NEEDS_REPLACEMENT = "needs_replacement"
    INSTALLATION = "installation"
    HANDOVER = "handover"
    COMPLETED = "completed"


class EventType(StrEnum):
    """Domain events recorded on the item activity log — append-only history.

    A meaningful business moment, never a raw field diff: enough to answer
    "who did what, when" without the noise of every column change.
    """

    MEASURED = "measured"
    FLAGGED = "flagged"
    FLAG_CLEARED = "flag_cleared"
    DISPATCHED = "dispatched"
    SUBTASK_DONE = "subtask_done"
    SUBTASK_UNDONE = "subtask_undone"
    INSTALLED = "installed"
    CHECKED_DONE = "checked_done"
    REPLACEMENT_REPORTED = "replacement_reported"
    REPLACEMENT_APPROVED = "replacement_approved"
    REPLACEMENT_REJECTED = "replacement_rejected"
    REPLACEMENT_SENT = "replacement_sent"
    REPLACEMENT_CLOSED = "replacement_closed"
    # The receiving half of a wrong-opening report: recorded on the opening the
    # door actually went into, so its own history explains where its door came
    # from and why its measurement/dispatch date appeared without an import.
    UNIT_RECEIVED = "unit_received"
    ADDED_ON_SITE = "added_on_site"


class ReplacementReason(StrEnum):
    """Why an opening is owed another door/frame.

    One closed list covering every incident: the timing of the damage is folded
    in (rather than living in a second "when did it happen" field) because it is
    what decides who bears the cost, and asking it as one question keeps the
    site form to a single dropdown.

    FITTED_ELSEWHERE and FITTED_FROM_ELSEWHERE are the two directions of the
    same event — reported from the opening whose door went missing, or from the
    opening that door turned up in. replacement_service normalises them into
    one record so the two are never double-counted.
    """

    DAMAGED_IN_TRANSIT = "damaged_in_transit"
    DAMAGED_ON_SITE = "damaged_on_site"
    DAMAGED_WHILE_FITTING = "damaged_while_fitting"
    DAMAGED_AFTER_FITTING = "damaged_after_fitting"
    WRONG_SIZE = "wrong_size"
    FITTED_ELSEWHERE = "fitted_elsewhere"
    FITTED_FROM_ELSEWHERE = "fitted_from_elsewhere"
    LOST = "lost"


class ReplacementFix(StrEnum):
    """What the office decided to do about it, chosen at approval time.

    REPAIR matters as much as REMAKE: a frame is grouted into the wall, so it is
    normally repaired in place rather than replaced.
    """

    REMAKE = "remake"
    REPAIR = "repair"
    USE_SPARE = "use_spare"
    WRITE_OFF = "write_off"


class CostBearer(StrEnum):
    """Who absorbs the material loss. Records accountability only — it never
    changes what a contractor is paid, because a re-fit is not paid for at all
    (the checklist is left exactly as it was; see ItemReplacement)."""

    FACTORY = "factory"
    TRANSPORT = "transport"
    SITE_TEAM = "site_team"
    BUILDER = "builder"
    UNKNOWN = "unknown"


class ReplacementState(StrEnum):
    """Where one replacement record has got to. A single field, not a
    ReviewStatus-plus-state pair: REJECTED is a terminal state here, same as
    CLOSED, rather than a second axis layered on top of REPORTED.

    REPORTED -> REJECTED (site staff got it wrong; the record stays, unedited)
             -> APPROVED (office accepted a fix — remake, repair, spare, or
                write off) -> SENT (remake only: the new unit left the
                factory) -> CLOSED (fitted, or the fix needed no fitting).

    Only REPORTED, APPROVED and SENT are open — those are what hold
    `Door.replacement_pending` / `Frame.replacement_pending` true, which in
    turn is what blocks handover. See domain.installation.item_stage.
    """

    REPORTED = "reported"
    REJECTED = "rejected"
    APPROVED = "approved"
    SENT = "sent"
    CLOSED = "closed"

    @property
    def is_open(self) -> bool:
        return self in (ReplacementState.REPORTED, ReplacementState.APPROVED, ReplacementState.SENT)
