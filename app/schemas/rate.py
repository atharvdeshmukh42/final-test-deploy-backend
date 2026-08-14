from pydantic import Field

from app.domain.enums import ItemKind
from app.schemas.common import StrictModel


class RateRead(StrictModel):
    item_kind: ItemKind
    type_code: str
    # Price for installing one item of this type, in paise. None = not yet priced.
    # On a contractor's card this is the *effective* price: theirs if they set
    # one, otherwise the project default's.
    price_paise: int | None
    # Door-only add-ons (always False/None for frame rows). has_polish and
    # mortise_lock_type_id describe the work, so they always come from the
    # default card; only the prices vary per contractor.
    has_polish: bool = False
    polish_price_paise: int | None = None
    mortise_lock_type_id: int | None = None
    # Denormalized so the rate card can show a name without a second fetch.
    mortise_lock_type_name: str | None = None
    mortise_price_paise: int | None = None

    # Only meaningful on a contractor's card: whether this row is their own
    # negotiated price rather than the inherited default, and what the default
    # says — so the UI can show what an override departs from and offer to
    # reset to it. Always False/None on the default card itself.
    is_override: bool = False
    default_price_paise: int | None = None
    default_polish_price_paise: int | None = None
    default_mortise_price_paise: int | None = None


class RateCardRead(StrictModel):
    """Every type the project could contain, priced or not, in display order."""

    project_id: int
    # Null = the project's default card; set = that contractor's effective card.
    contractor_id: int | None = None
    rates: list[RateRead]


class RateInput(StrictModel):
    item_kind: ItemKind
    type_code: str = Field(min_length=1, max_length=8)
    # Null clears the rate for this type; otherwise a whole, non-negative paise amount.
    price_paise: int | None = Field(default=None, ge=0, le=100_000_000)
    # Door-only add-ons; ignored (forced False/None) for frame rows server-side.
    has_polish: bool = False
    polish_price_paise: int | None = Field(default=None, ge=0, le=100_000_000)
    mortise_lock_type_id: int | None = None
    mortise_price_paise: int | None = Field(default=None, ge=0, le=100_000_000)


class RateCardUpdate(StrictModel):
    rates: list[RateInput] = Field(min_length=1, max_length=200)
