"""Pure spreadsheet parsing: bytes in, dataclasses out. No database, no HTTP.

Reads data rows off a worksheet given a resolved `ReportSpec`. How the spec is
built is not this module's concern — `dynamic.infer_spec` derives it from the
file's own header rows.
"""

from dataclasses import dataclass, field

from app.domain.excel.spec import ImportMode, ReportSpec
from app.domain.numbering import InvalidFlatNumberError, floor_from_flat, normalise_flat_number


@dataclass(frozen=True)
class ParsedItem:
    type_code: str
    values: dict[str, float | int]


@dataclass(frozen=True)
class ParsedRow:
    row_index: int
    flat_number: str
    floor_number: str
    items: list[ParsedItem]


@dataclass(frozen=True)
class RowWarning:
    row_index: int
    reason: str


@dataclass
class ParseResult:
    spec_name: str
    rows: list[ParsedRow] = field(default_factory=list)
    warnings: list[RowWarning] = field(default_factory=list)

    @property
    def rows_skipped(self) -> int:
        return len(self.warnings)


def _cell(row: tuple, index: int) -> object:
    return row[index] if index < len(row) else None


def _as_number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _resolve_floor(raw_row: tuple, spec: ReportSpec, flat_number: str) -> str:
    """Use the sheet's explicit floor column when it carries a usable value,
    otherwise fall back to deriving the floor from the flat number."""
    if spec.floor_col is not None:
        raw_floor = _cell(raw_row, spec.floor_col)
        if raw_floor is not None and str(raw_floor).strip() != "":
            try:
                return normalise_flat_number(raw_floor)
            except InvalidFlatNumberError:
                pass
    return floor_from_flat(flat_number)


_CREATE_MODES = (ImportMode.CREATE_DOORS, ImportMode.CREATE_FRAMES)


def _parse_items(raw_row: tuple, spec: ReportSpec) -> list[ParsedItem]:
    items: list[ParsedItem] = []
    for block in spec.blocks:
        values: dict[str, float | int] = {}
        skip_block = False
        for field_name, field_offset in block.fields:
            raw = _cell(raw_row, block.start_col + field_offset)
            # An "N.A"/"NO" cell means this type does not exist for this flat, so
            # the whole block is skipped and no item is created for it.
            if isinstance(raw, str) and raw.strip().upper() in spec.skip_values:
                skip_block = True
                break
            number = _as_number(raw)
            if number is not None:
                values[field_name] = number
        if skip_block:
            continue
        if not values:
            # No measurement yet. A blank (non-'N.A') block means the type applies
            # to this flat but hasn't been measured — create it Pending — but only
            # for the create imports; dispatch treats a blank block as "no signal".
            if spec.emit_unmeasured and spec.mode in _CREATE_MODES:
                items.append(ParsedItem(type_code=block.type_code, values={}))
            continue
        if "qty" in values:
            qty = int(values["qty"])
            if qty <= 0:
                continue
            values["qty"] = qty
        items.append(ParsedItem(type_code=block.type_code, values=values))
    return items


def parse_rows(worksheet: object, spec: ReportSpec) -> ParseResult:
    """Read data rows off an already-opened worksheet using a resolved spec.

    Shared by the positional path (`parse`) and the header-driven path
    (`dynamic.parse_dynamic`); it makes no assumptions about how `spec` was built.
    """
    result = ParseResult(spec_name=spec.name)

    for offset, raw_row in enumerate(
        worksheet.iter_rows(min_row=spec.first_data_row + 1, values_only=True)  # type: ignore[attr-defined]
    ):
        row_index = spec.first_data_row + offset
        raw_flat = _cell(raw_row, spec.flat_col)
        if raw_flat is None or str(raw_flat).strip() == "":
            continue

        try:
            flat_number = normalise_flat_number(raw_flat)
            floor_number = _resolve_floor(raw_row, spec, flat_number)
        except InvalidFlatNumberError as exc:
            # The prototype used a bare `except:` here and dropped the row silently.
            result.warnings.append(RowWarning(row_index, str(exc)))
            continue

        items = _parse_items(raw_row, spec)
        if items:
            result.rows.append(ParsedRow(row_index, flat_number, floor_number, items))

    return result
