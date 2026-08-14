"""The master list of door and frame types — every type that *can* exist.

Any given project uses only the subset its imported spreadsheet contains; types
are not fixed per project. So this list is **advisory, not enforced** — the
importer and the rate card accept whatever codes they encounter. It is used as:

* the full reference list printed down column A of the Type-2 import-template
  export (the standard template shows every available type),
* the display order for the rate card and exports (types on this list come first,
  in this order; anything else is appended after),
* a soft check that *warns* on codes not seen here (likely typos) — never rejects.

Doors and frames keep separate lists so they can diverge, even though they hold
the same values today.
"""

from app.domain.enums import ItemKind

# Order is the order shown in the standard import template's reference column.
DOOR_TYPE_CODES: tuple[str, ...] = (
    "MD", "BED 1", "BED 2", "KT", "BATH1", "BED3", "BATH 2", "BATH 3", "CT", "MT",
    "GT", "DRB", "MB", "GB", "CB", "balcony", "stairecase", "Door", "other", "BATH",
)

# A separate list from doors (currently identical) so the two can diverge without
# one silently changing the other.
FRAME_TYPE_CODES: tuple[str, ...] = (
    "MD", "BED 1", "BED 2", "KT", "BATH1", "BED3", "BATH 2", "BATH 3", "CT", "MT",
    "GT", "DRB", "MB", "GB", "CB", "balcony", "stairecase", "Door", "other", "BATH",
)

TYPE_CODES_BY_KIND: dict[ItemKind, tuple[str, ...]] = {
    ItemKind.DOOR: DOOR_TYPE_CODES,
    ItemKind.FRAME: FRAME_TYPE_CODES,
}


def is_valid_type(kind: ItemKind, type_code: str) -> bool:
    """Whether a code is on the master list. Advisory only — used to warn on likely
    typos, not to reject imports (projects may legitimately carry other codes)."""
    return type_code in TYPE_CODES_BY_KIND[kind]
