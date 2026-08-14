from fastapi import APIRouter
from pydantic import BaseModel

from app.domain.enums import ItemKind, ItemStatus, Phase
from app.domain.installation import POLISH_SUBTASKS, SUBTASKS_BY_KIND

router = APIRouter(prefix="/meta", tags=["meta"])

# Free-text is still allowed; these are the quick-pick options the flag dialog
# offers. Builder reasons are why a measurement/installation step is blocked,
# and which set it shows depends on the item's phase. Carpenter reasons are
# on-site carpentry defects found on the item itself, and which set it shows
# depends on the item's kind (frame vs door).
BUILDER_FLAG_REASONS: dict[str, list[str]] = {
    "measurement": [
        "No Gypsum",
        "Civil Work Pending",
        "Material Lift",
        "Not Required by Engineer",
    ],
    "installation": [
        "No Flooring",
        "Frame Not Installed",
        "Frame Damaged",
        "Not Required by Engineer",
    ],
}

CARPENTER_FLAG_REASONS: dict[str, list[str]] = {
    "frame": [
        "45° Putti Not Filled",
        "Frame Damaged",
        "Alignment Not Proper",
        "Top / Back Gap",
    ],
    "door": [
        "Door Gap Not Proper",
        "Door Damage",
        "Scratches on Door",
        "Hardware Not Installed",
        "Lock Problem",
    ],
}


class OptionOut(BaseModel):
    value: str
    label: str


class ReplacementReasonOut(OptionOut):
    # True for the two "fitted at another opening" reasons — the frontend
    # only shows the target-opening picker when this is set.
    needs_target: bool = False


# One closed list, order matters (shown top to bottom in the dropdown).
REPLACEMENT_REASONS: list[ReplacementReasonOut] = [
    ReplacementReasonOut(value="damaged_while_fitting", label="Damaged while fitting"),
    ReplacementReasonOut(value="damaged_in_transit", label="Damaged in transit"),
    ReplacementReasonOut(value="damaged_on_site", label="Damaged on site, before fitting"),
    ReplacementReasonOut(value="damaged_after_fitting", label="Damaged after fitting"),
    ReplacementReasonOut(value="wrong_size", label="Wrong size made"),
    ReplacementReasonOut(
        value="fitted_elsewhere", label="Fitted at another opening", needs_target=True
    ),
    ReplacementReasonOut(
        value="fitted_from_elsewhere",
        label="A door from another opening was fitted here",
        needs_target=True,
    ),
    ReplacementReasonOut(value="lost", label="Lost on site"),
]

REPLACEMENT_FIXES: list[OptionOut] = [
    OptionOut(value="remake", label="Remake & send"),
    OptionOut(value="repair", label="Repair on site"),
    OptionOut(value="use_spare", label="Use spare already on site"),
    OptionOut(value="write_off", label="Write off — no replacement"),
]

COST_BEARERS: list[OptionOut] = [
    OptionOut(value="site_team", label="Site team"),
    OptionOut(value="factory", label="Factory"),
    OptionOut(value="transport", label="Transport"),
    OptionOut(value="builder", label="Builder — chargeable"),
]


class SubTaskOut(BaseModel):
    field: str
    label: str
    weight: int
    group: str
    # Retention steps carry payout weight but are excluded from the site checklist.
    retention: bool = False


class MetaOut(BaseModel):
    subtasks: dict[str, list[SubTaskOut]]
    # Door-only, conditional add-on checklist: only applies to a door whose
    # rate-card type has polish enabled — see RateRead.has_polish. Kept
    # separate from `subtasks` because, unlike those, it isn't universal to
    # every item of its kind.
    polish_subtasks: list[SubTaskOut]
    phases: list[str]
    statuses: list[str]
    # Keyed by phase ("measurement" | "installation"); the Builder tab picks the set.
    flag_reasons: dict[str, list[str]]
    # Keyed by item kind ("frame" | "door"); the Carpenter tab picks the set.
    carpenter_flag_reasons: dict[str, list[str]]
    # The Replacement tab's three dropdowns.
    replacement_reasons: list[ReplacementReasonOut]
    replacement_fixes: list[OptionOut]
    cost_bearers: list[OptionOut]


@router.get("/installation", response_model=MetaOut)
def read_meta() -> MetaOut:
    """Business rules the UI renders from, so weights live in one place only."""
    return MetaOut(
        subtasks={
            kind.value: [SubTaskOut(**vars(t)) for t in tasks]
            for kind, tasks in SUBTASKS_BY_KIND.items()
        },
        polish_subtasks=[SubTaskOut(**vars(t)) for t in POLISH_SUBTASKS],
        phases=[p.value for p in Phase],
        statuses=[s.value for s in ItemStatus],
        flag_reasons=BUILDER_FLAG_REASONS,
        carpenter_flag_reasons=CARPENTER_FLAG_REASONS,
        replacement_reasons=REPLACEMENT_REASONS,
        replacement_fixes=REPLACEMENT_FIXES,
        cost_bearers=COST_BEARERS,
    )


__all__ = ["router", "ItemKind"]
