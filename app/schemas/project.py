from datetime import datetime

from pydantic import Field

from app.domain.enums import ProjectStatus
from app.schemas.common import ORMModel, StrictModel
from app.schemas.item import DoorRead, FrameRead


class ContractorRef(ORMModel):
    """Just enough of a contractor to label a project without a second request."""

    id: int
    name: str
    company: str | None


class ContactRead(ORMModel):
    id: int
    name: str
    phone: str


class ContactInput(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str = Field(min_length=1, max_length=32)


class ContactListUpdate(StrictModel):
    contacts: list[ContactInput] = Field(default_factory=list, max_length=50)


class ProjectCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    customer_name: str | None = Field(default=None, max_length=200)


class ProjectUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    customer_name: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=1000)
    phone: str | None = Field(default=None, max_length=32)
    map_link: str | None = Field(default=None, max_length=500)
    # Pre-fill amounts for the rate card's polish/mortise checkboxes; do not
    # themselves affect payout.
    default_polish_price_paise: int | None = Field(default=None, ge=0, le=100_000_000)
    default_mortise_price_paise: int | None = Field(default=None, ge=0, le=100_000_000)
    status: ProjectStatus | None = None


class ContractorAssign(StrictModel):
    """Set the project-wide default contractor — whoever covers the floors and
    flats not assigned to somebody else. Use the assignments endpoint to split
    a project up."""

    # Null unassigns the project's default contractor.
    contractor_id: int | None = None
    # Freeze the outgoing contractor's earnings before the switch. Off only to
    # correct an assignment made in error — see assignment_service.reconcile.
    capture_handover: bool = True


class StaffRef(ORMModel):
    """Just enough of a site-staff user to list who's assigned to a project."""

    id: int
    full_name: str | None
    username: str


class StaffAssign(StrictModel):
    # The full set of site-staff user ids that should be assigned to the
    # project; the server reconciles additions and removals against it.
    user_ids: list[int] = Field(default_factory=list)


class ProjectStaffRead(StrictModel):
    """Who's on the project, plus the staff the caller could add."""

    assigned: list[StaffRef]
    available: list[StaffRef]


class ProjectRead(ORMModel):
    id: int
    name: str | None
    customer_name: str | None
    status: ProjectStatus = ProjectStatus.ACTIVE
    created_at: datetime | None
    # The project-wide *default* contractor. Floors and flats can each override
    # it, so this is not necessarily the only firm on site — see
    # `contractor_count`, and the assignments endpoint for the full split.
    contractor_id: int | None = None
    contractor: ContractorRef | None = None
    # How many distinct contractors are working the project. Populated on the
    # list endpoint (one grouped query for the page); 0 elsewhere, where the
    # caller has the project itself and can ask for its assignments.
    contractor_count: int = 0
    location: str | None = None
    address: str | None = None
    phone: str | None = None
    map_link: str | None = None
    default_polish_price_paise: int | None = None
    default_mortise_price_paise: int | None = None
    contacts: list[ContactRead] = []


class PhaseCount(StrictModel):
    phase: str
    count: int


class StatusCount(StrictModel):
    status: str
    count: int


class StageCount(StrictModel):
    """One rung of the installation funnel: how many items of a kind have cleared
    this sub-stage."""

    kind: str
    field: str
    label: str
    done: int
    total: int


class ProjectSummary(ProjectRead):
    """Roll-up shown on the project view, above the floor grid."""

    floors_count: int
    flats_count: int
    doors_count: int
    frames_count: int
    items_count: int
    flagged_count: int
    completed_count: int
    dispatched_count: int
    measured_count: int
    not_dispatched_count: int
    handover_count: int
    needs_replacement_count: int
    overall_progress_pct: int
    by_phase: list[PhaseCount]
    by_status: list[StatusCount]
    install_stages: list[StageCount]


class FlatRead(ORMModel):
    id: int
    floor_id: int | None
    flat_number: str | None
    doors: list[DoorRead] = []
    frames: list[FrameRead] = []


class FloorRead(ORMModel):
    id: int
    project_id: int | None
    floor_number: str | None
    flats: list[FlatRead] = []


class ProjectStructure(ProjectRead):
    floors: list[FloorRead] = []
