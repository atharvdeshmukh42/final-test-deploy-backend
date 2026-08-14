"""Contractor payout maths.

A contractor is paid per door/frame they install, at a fixed price per type,
pro-rated by how far installation has progressed: a type priced at ₹500 that is
80% installed earns ₹400. Progress reuses `installation.progress_pct`, the same
value the floor view shows, so payout can never disagree with what the site sees.

Money is handled in integer paise (1 rupee = 100 paise) throughout. Rupee floats
lose precision once summed over hundreds of items; paise are exact.
"""

from dataclasses import dataclass

from app.domain.enums import ItemKind
from app.domain.installation import mortise_progress_pct, polish_progress_pct, progress_pct


@dataclass(frozen=True)
class ItemEarning:
    kind: ItemKind
    type_code: str
    progress_pct: int
    rate_paise: int | None
    # rate_paise × progress_pct / 100, floored to whole paise. Zero when unrated.
    earned_paise: int


def item_earning(item: object, kind: ItemKind, rate_paise: int | None) -> ItemEarning:
    pct = progress_pct(item, kind)
    type_code = getattr(item, "door_type" if kind is ItemKind.DOOR else "frame_type", None) or ""
    earned = 0 if rate_paise is None else (rate_paise * pct) // 100
    return ItemEarning(
        kind=kind,
        type_code=type_code,
        progress_pct=pct,
        rate_paise=rate_paise,
        earned_paise=earned,
    )


@dataclass(frozen=True)
class DoorAddon:
    """A door type's polish/mortise-lock selection from the rate card. Each
    add-on is earned on its own progress-weighted schedule (see
    installation.polish_progress_pct / mortise_progress_pct) — strictly
    additive on top of the base door rate, never folded into it."""

    has_polish: bool
    polish_price_paise: int | None
    has_mortise: bool
    mortise_price_paise: int | None


def door_addon_earning(item: object, addon: "DoorAddon | None") -> tuple[int, int]:
    """Returns (mortise_earned_paise, polish_earned_paise) for one door."""
    if addon is None:
        return 0, 0
    mortise = (
        (addon.mortise_price_paise * mortise_progress_pct(item)) // 100
        if addon.has_mortise and addon.mortise_price_paise
        else 0
    )
    polish = (
        (addon.polish_price_paise * polish_progress_pct(item)) // 100
        if addon.has_polish and addon.polish_price_paise
        else 0
    )
    return mortise, polish


@dataclass(frozen=True)
class TypeBreakdown:
    kind: ItemKind
    type_code: str
    item_count: int
    rate_paise: int | None
    # Sum of each item's individual (floored) earning, INCLUDING mortise/polish
    # add-ons — this is the number that should match the payment total.
    earned_paise: int
    # Add-on earnings broken out separately (0 for frames/unselected doors),
    # so a rate-card row can show "base + mortise + polish" instead of one lump.
    mortise_earned_paise: int = 0
    polish_earned_paise: int = 0


@dataclass(frozen=True)
class UnratedType:
    kind: ItemKind
    type_code: str


@dataclass(frozen=True)
class UnpricedAddon:
    """A door type with polish and/or mortise selected but no price set, so
    that add-on work currently earns nothing — surfaced so it gets caught
    before money is silently lost, same spirit as UnratedType."""

    type_code: str
    missing_polish_price: bool
    missing_mortise_price: bool


@dataclass(frozen=True)
class ProjectPayout:
    total_paise: int
    lines: list[TypeBreakdown]
    # (kind, type) combinations where work has been done but no rate is set, so
    # that work is currently earning nothing. Qualified by kind because the same
    # code (e.g. MD) exists for both doors and frames and may be priced for one
    # but not the other. Types with no progress yet are not flagged — nothing is
    # being under-counted until work starts.
    unrated: list[UnratedType]
    unpriced_addons: list[UnpricedAddon]


def compute_project_payout(
    items: list[tuple[object, ItemKind]],
    rates: dict[tuple[ItemKind, str], int],
    door_addons: dict[str, DoorAddon] | None = None,
) -> ProjectPayout:
    """`rates` maps (kind, type_code) -> price in paise. Missing keys earn nothing.
    `door_addons` maps a door type_code -> its polish/mortise selection; only
    consulted for ItemKind.DOOR items, additive on top of the base rate."""
    door_addons = door_addons or {}
    counts: dict[tuple[ItemKind, str], int] = {}
    earned: dict[tuple[ItemKind, str], int] = {}
    mortise_earned: dict[tuple[ItemKind, str], int] = {}
    polish_earned: dict[tuple[ItemKind, str], int] = {}
    unrated: set[tuple[ItemKind, str]] = set()

    for item, kind in items:
        type_code = _type_of(item, kind)
        key = (kind, type_code)
        rate = rates.get(key)
        earning = item_earning(item, kind, rate)
        counts[key] = counts.get(key, 0) + 1

        mortise_add, polish_add = (
            door_addon_earning(item, door_addons.get(type_code))
            if kind is ItemKind.DOOR
            else (0, 0)
        )
        earned[key] = earned.get(key, 0) + earning.earned_paise + mortise_add + polish_add
        mortise_earned[key] = mortise_earned.get(key, 0) + mortise_add
        polish_earned[key] = polish_earned.get(key, 0) + polish_add

        if rate is None and earning.type_code and earning.progress_pct > 0:
            unrated.add(key)

    lines = [
        TypeBreakdown(
            kind=kind,
            type_code=type_code,
            item_count=counts[(kind, type_code)],
            rate_paise=rates.get((kind, type_code)),
            earned_paise=earned[(kind, type_code)],
            mortise_earned_paise=mortise_earned.get((kind, type_code), 0),
            polish_earned_paise=polish_earned.get((kind, type_code), 0),
        )
        for (kind, type_code) in sorted(counts, key=lambda k: (k[0].value, k[1]))
    ]

    unpriced_addons = []
    for type_code, addon in sorted(door_addons.items()):
        missing_polish = addon.has_polish and not addon.polish_price_paise
        missing_mortise = addon.has_mortise and not addon.mortise_price_paise
        if missing_polish or missing_mortise:
            unpriced_addons.append(
                UnpricedAddon(
                    type_code=type_code,
                    missing_polish_price=missing_polish,
                    missing_mortise_price=missing_mortise,
                )
            )

    return ProjectPayout(
        total_paise=sum(earned.values()),
        lines=lines,
        unrated=[
            UnratedType(kind=kind, type_code=code)
            for (kind, code) in sorted(unrated, key=lambda k: (k[0].value, k[1]))
        ],
        unpriced_addons=unpriced_addons,
    )


def _type_of(item: object, kind: ItemKind) -> str:
    return getattr(item, "door_type" if kind is ItemKind.DOOR else "frame_type", None) or ""
