"""Per-project rate card: the price (in paise) to install each door/frame type.

Types are not a fixed catalog — the planner assigns a different set of types per
project — so the card lists the types actually present in *this* project (plus any
type already priced), not a global list. Prices are still keyed by (kind, type).

Doors, additionally, may carry two priced add-ons: polish and a mortise lock
(picked from the project's MortiseLockType catalog). Both are strictly
door-only — a frame row's add-on fields are always forced back to
False/None here, regardless of what the client sends.

A project can be split between several contractors, each on their own terms, so
the card comes in two layers (see ProjectRate):

- the **default card** (`contractor_id=None`), which is also where the add-on
  *selection* lives — whether a door type needs polish or a mortise lock is a
  fact about the work, the same for everyone on site;
- a contractor's **override card**, which varies the three *prices* and nothing
  else. Anything they haven't priced falls through to the default.

`rate_book` resolves the two layers in one query; use it whenever more than one
contractor's prices are needed at once (the payout path always does).
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.catalog import TYPE_CODES_BY_KIND
from app.domain.enums import ItemKind
from app.domain.payout import DoorAddon
from app.models import Door, Flat, Floor, Frame, MortiseLockType, ProjectRate
from app.schemas.rate import RateCardRead, RateInput, RateRead


@dataclass(frozen=True)
class RateBook:
    """Every rate row on a project, resolved on demand for any contractor.

    Loaded once and reused, because payout has to price each item under its own
    holder's card and a project can have several holders — one query beats one
    per contractor.
    """

    # (kind, type_code) -> row, for the default card.
    default: dict[tuple[ItemKind, str], ProjectRate] = field(default_factory=dict)
    # contractor_id -> (kind, type_code) -> row.
    overrides: dict[int, dict[tuple[ItemKind, str], ProjectRate]] = field(default_factory=dict)

    def _rows(self, key: tuple[ItemKind, str], contractor_id: int | None):
        """The override row (if any) and the default row for one type."""
        override = self.overrides.get(contractor_id, {}).get(key) if contractor_id else None
        return override, self.default.get(key)

    def price(self, kind: ItemKind, type_code: str, contractor_id: int | None) -> int | None:
        override, base = self._rows((kind, type_code), contractor_id)
        if override is not None and override.price_paise is not None:
            return override.price_paise
        return base.price_paise if base is not None else None

    def rates_map(self, contractor_id: int | None = None) -> dict[tuple[ItemKind, str], int]:
        """(kind, type_code) -> price, for domain.payout. Types resolving to no
        price are left out entirely, which is what marks them unrated."""
        own = self.overrides.get(contractor_id, {}) if contractor_id else {}
        keys = set(self.default) | set(own)
        resolved = {key: self.price(key[0], key[1], contractor_id) for key in keys}
        return {key: price for key, price in resolved.items() if price is not None}

    def door_addons(self, contractor_id: int | None = None) -> dict[str, DoorAddon]:
        """Door type_code -> its polish/mortise selection, for domain.payout.

        Selection comes from the default card (it describes the work); the
        prices come from the contractor's override when they set one.
        """
        addons: dict[str, DoorAddon] = {}
        for (kind, type_code), base in self.default.items():
            if kind is not ItemKind.DOOR:
                continue
            override, _ = self._rows((kind, type_code), contractor_id)
            addons[type_code] = DoorAddon(
                has_polish=bool(base.has_polish),
                polish_price_paise=_first_set(
                    override.polish_price_paise if override else None, base.polish_price_paise
                ),
                has_mortise=base.mortise_lock_type_id is not None,
                mortise_price_paise=_first_set(
                    override.mortise_price_paise if override else None, base.mortise_price_paise
                ),
            )
        return addons


def _first_set(override: int | None, base: int | None) -> int | None:
    return override if override is not None else base


def rate_book(db: Session, project_id: int) -> RateBook:
    book = RateBook()
    for row in db.scalars(select(ProjectRate).where(ProjectRate.project_id == project_id)):
        key = (ItemKind(row.item_kind), row.type_code)
        if row.contractor_id is None:
            book.default[key] = row
        else:
            book.overrides.setdefault(row.contractor_id, {})[key] = row
    return book


def rates_map(
    db: Session, project_id: int, contractor_id: int | None = None
) -> dict[tuple[ItemKind, str], int]:
    return rate_book(db, project_id).rates_map(contractor_id)


def door_addons_map(
    db: Session, project_id: int, contractor_id: int | None = None
) -> dict[str, DoorAddon]:
    return rate_book(db, project_id).door_addons(contractor_id)


def door_has_polish(db: Session, project_id: int, door_type: str) -> bool:
    """Whether this door type needs polishing — a project-wide fact, so it is
    read off the default card and never varies by contractor."""
    row = db.scalars(
        select(ProjectRate).where(
            ProjectRate.project_id == project_id,
            ProjectRate.contractor_id.is_(None),
            ProjectRate.item_kind == ItemKind.DOOR.value,
            ProjectRate.type_code == door_type,
        )
    ).one_or_none()
    return bool(row and row.has_polish)


def _distinct_types(db: Session, project_id: int, model: type, type_col) -> set[str]:
    rows = db.scalars(
        select(type_col)
        .join(Flat, model.flat_id == Flat.id)
        .join(Floor, Flat.floor_id == Floor.id)
        .where(Floor.project_id == project_id, type_col.is_not(None))
        .distinct()
    ).all()
    return {code for code in rows if code}


def types_present(db: Session, project_id: int) -> dict[ItemKind, set[str]]:
    """The distinct door/frame type codes that appear in the project's items."""
    return {
        ItemKind.DOOR: _distinct_types(db, project_id, Door, Door.door_type),
        ItemKind.FRAME: _distinct_types(db, project_id, Frame, Frame.frame_type),
    }


def _ordered(codes: set[str], kind: ItemKind) -> list[str]:
    """Catalog types first (in display order), then any extras alphabetically."""
    catalog = TYPE_CODES_BY_KIND[kind]
    in_catalog = [c for c in catalog if c in codes]
    extras = sorted(c for c in codes if c not in catalog)
    return in_catalog + extras


def read_card(db: Session, project_id: int, contractor_id: int | None = None) -> RateCardRead:
    """The types this project actually contains (plus any already-priced), each
    priced or not, in display order.

    With no contractor this is the default card. With one it is that
    contractor's *effective* card — their own prices where they set them, the
    default's everywhere else — and each row carries the default alongside, so
    the UI can show what an override is departing from.
    """
    book = rate_book(db, project_id)
    present = types_present(db, project_id)
    own = book.overrides.get(contractor_id, {}) if contractor_id else {}

    lock_ids = {
        row.mortise_lock_type_id
        for row in book.default.values()
        if row.mortise_lock_type_id is not None
    }
    lock_names: dict[int, str] = {}
    if lock_ids:
        lock_names = dict(
            db.execute(
                select(MortiseLockType.id, MortiseLockType.name).where(
                    MortiseLockType.id.in_(lock_ids)
                )
            ).all()
        )

    rates: list[RateRead] = []
    for kind in (ItemKind.DOOR, ItemKind.FRAME):
        codes = set(present.get(kind, set())) | {code for (k, code) in book.default if k == kind}
        codes |= {code for (k, code) in own if k == kind}
        for code in _ordered(codes, kind):
            key = (kind, code)
            base = book.default.get(key)
            override = own.get(key)
            is_door = kind is ItemKind.DOOR
            rates.append(
                RateRead(
                    item_kind=kind,
                    type_code=code,
                    price_paise=book.price(kind, code, contractor_id),
                    has_polish=bool(base.has_polish) if base and is_door else False,
                    polish_price_paise=_first_set(
                        override.polish_price_paise if override else None,
                        base.polish_price_paise if base else None,
                    ),
                    mortise_lock_type_id=base.mortise_lock_type_id if base else None,
                    mortise_lock_type_name=(
                        lock_names.get(base.mortise_lock_type_id)
                        if base and base.mortise_lock_type_id
                        else None
                    ),
                    mortise_price_paise=_first_set(
                        override.mortise_price_paise if override else None,
                        base.mortise_price_paise if base else None,
                    ),
                    is_override=override is not None,
                    default_price_paise=base.price_paise if base else None,
                    default_polish_price_paise=base.polish_price_paise if base else None,
                    default_mortise_price_paise=base.mortise_price_paise if base else None,
                )
            )
    return RateCardRead(project_id=project_id, contractor_id=contractor_id, rates=rates)


def update_card(
    db: Session, project_id: int, updates: list[RateInput], contractor_id: int | None = None
) -> RateCardRead:
    """Write the default card, or one contractor's override card.

    An override row only ever carries prices: whether a door type needs polish
    or a mortise lock is set on the default card and inherited from there, so
    those fields are ignored on an override however they arrive. Clearing every
    price on an override deletes the row, dropping that type back to the
    default rather than pricing it at nothing.
    """
    is_override = contractor_id is not None
    existing = {
        (ItemKind(r.item_kind), r.type_code): r
        for r in db.scalars(
            select(ProjectRate).where(
                ProjectRate.project_id == project_id,
                ProjectRate.contractor_id == contractor_id
                if is_override
                else ProjectRate.contractor_id.is_(None),
            )
        )
    }
    # Selection is only ever read off the default card, so an override needs it
    # to decide whether a submitted add-on price is meaningful at all.
    defaults = (
        {
            (ItemKind(r.item_kind), r.type_code): r
            for r in db.scalars(
                select(ProjectRate).where(
                    ProjectRate.project_id == project_id, ProjectRate.contractor_id.is_(None)
                )
            )
        }
        if is_override
        else existing
    )

    # Type codes are open (set per project by the planner), so any non-empty code
    # is accepted — the schema already bounds length; the catalog is not enforced.
    for update in updates:
        key = (update.item_kind, update.type_code)
        row = existing.get(key)
        base = defaults.get(key)
        is_door = update.item_kind is ItemKind.DOOR

        if is_override:
            # Inherited, never set here.
            has_polish = bool(base.has_polish) if base and is_door else False
            mortise_lock_type_id = base.mortise_lock_type_id if base and is_door else None
        else:
            # Polish/mortise are door-only: force them off for frame rows regardless
            # of what the client sent.
            has_polish = bool(update.has_polish) if is_door else False
            mortise_lock_type_id = update.mortise_lock_type_id if is_door else None

        polish_price = update.polish_price_paise if is_door else None
        mortise_price = update.mortise_price_paise if is_door else None

        if is_override:
            # Nothing to keep an override alive but a price of its own.
            clears_to_empty = (
                update.price_paise is None and polish_price is None and mortise_price is None
            )
        else:
            clears_to_empty = (
                update.price_paise is None
                and not has_polish
                and mortise_lock_type_id is None
            )
        if clears_to_empty:
            # Nothing left to keep this row alive: remove it so the type reads
            # as fully "unset" again (or, on an override, falls back to default).
            if row is not None:
                db.delete(row)
            continue

        if row is not None:
            row.price_paise = update.price_paise
            row.has_polish = has_polish
            row.polish_price_paise = polish_price if has_polish else None
            row.mortise_lock_type_id = mortise_lock_type_id
            row.mortise_price_paise = mortise_price if mortise_lock_type_id else None
        else:
            db.add(
                ProjectRate(
                    project_id=project_id,
                    contractor_id=contractor_id,
                    item_kind=update.item_kind.value,
                    type_code=update.type_code,
                    price_paise=update.price_paise,
                    has_polish=has_polish,
                    polish_price_paise=polish_price if has_polish else None,
                    mortise_lock_type_id=mortise_lock_type_id,
                    mortise_price_paise=mortise_price if mortise_lock_type_id else None,
                )
            )

    db.commit()
    return read_card(db, project_id, contractor_id)
