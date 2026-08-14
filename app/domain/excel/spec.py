from dataclasses import dataclass, field
from enum import StrEnum


class ImportMode(StrEnum):
    CREATE_DOORS = "create_doors"
    CREATE_FRAMES = "create_frames"


@dataclass(frozen=True)
class ItemBlock:
    """One item type's contiguous group of columns.

    `start_col` is 0-based. `fields` maps a model attribute to its offset from
    `start_col`, so a (Height, Width, Qty) block is stride 3 and a (Height, Width)
    block is stride 2.
    """

    start_col: int
    type_code: str
    fields: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class ReportSpec:
    name: str
    sheet: str
    """Resolved by NAME. Resolving by position silently read the wrong sheet before."""

    header_row: int
    """0-based row holding the item type codes. Validated against `blocks`."""

    first_data_row: int
    flat_col: int
    mode: ImportMode
    blocks: tuple[ItemBlock, ...]
    skip_values: frozenset[str] = field(
        default_factory=lambda: frozenset({"NO", "N/A", "N.A", "-"})
    )
    floor_col: int | None = None
    """0-based column holding an explicit floor number. When None (positional
    reports) or blank in a row, the floor is derived from the flat number."""

    emit_unmeasured: bool = False
    """Create an item for a type that applies to a flat even when no measurement
    is filled in yet (a blank, non-'N.A' block). The planner assigns types before
    measuring on site, so an assigned-but-unmeasured door must still be created as
    Pending. 'N.A' still means the type does not apply and is never emitted. Only
    honoured for CREATE_DOORS/CREATE_FRAMES; dispatch keeps presence-based emission."""

    def field_offset(self, name: str) -> int | None:
        for block in self.blocks:
            for field_name, offset in block.fields:
                if field_name == name:
                    return offset
        return None
