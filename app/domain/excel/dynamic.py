"""Header-driven parsing for the planner's exports.

The aquil.net "Planned Configuration" planners let staff pick *which* door/frame
types apply per flat-type, so every project's spreadsheet has a different set of
columns, a sheet named after the order number, and a stride that depends on how
many fields each type carries (doors: Height/Width [+Qty]; frames: Wall Width/
Height/Width). A fixed positional template therefore cannot match real files.

Instead of matching a template, we *infer* one from the file's own two header
rows — a type-code row sitting directly above a field-label row — and then hand
the resulting `ReportSpec` to the shared `parser.parse_rows` loop. An "N.A" cell
means that type does not exist for that flat, so no record is created for it.
"""

import logging
import re

from app.core.exceptions import SpreadsheetParseError
from app.domain.catalog import is_valid_type
from app.domain.enums import ItemKind
from app.domain.excel.parser import ParseResult, parse_rows
from app.domain.excel.reader import ZipGuardConfig, open_sheet, sheet_names
from app.domain.excel.spec import ImportMode, ItemBlock, ReportSpec

logger = logging.getLogger(__name__)

# How many rows from the top to scan for the field-label header row.
_HEADER_SCAN_ROWS = 8

# Field-label (row below the type codes) -> model attribute.
_FIELD_LABELS: dict[str, str] = {
    "height": "height",
    "width": "width",
    "wallwidth": "wall_width",
    "qty": "qty",
    "quantity": "qty",
}
# Labels in the type-code row that are columns, not door/frame types.
_FLAT_LABELS = frozenset({"flatno", "flatnumber", "flatnos", "flatnumbers"})
_FLOOR_LABELS = frozenset({"floorno", "floornumber"})
_IGNORED_LABELS = frozenset({"noofdoors", "noofframes", "srno", "srnumber", "sno", "no"})

_MODE_NAME = {ImportMode.CREATE_DOORS: "building-plan", ImportMode.CREATE_FRAMES: "frame-plan"}
_MODE_KIND = {ImportMode.CREATE_DOORS: ItemKind.DOOR, ImportMode.CREATE_FRAMES: ItemKind.FRAME}


def _normalise(value: object) -> str:
    """Lower-case and strip non-alphanumerics: 'Wall Width' -> 'wallwidth'."""
    if value is None:
        return ""
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def _is_field_label(value: object) -> bool:
    return _normalise(value) in _FIELD_LABELS


def _read_top_rows(worksheet: object) -> list[tuple]:
    return list(
        worksheet.iter_rows(  # type: ignore[attr-defined]
            min_row=1, max_row=_HEADER_SCAN_ROWS, values_only=True
        )
    )


def _find_field_row_index(rows: list[tuple]) -> int | None:
    """The first scanned row that carries any recognised field label."""
    for i, row in enumerate(rows):
        if any(_is_field_label(cell) for cell in row):
            return i
    return None


def _is_type_code(cell: object) -> bool:
    if cell is None or str(cell).strip() == "":
        return False
    norm = _normalise(cell)
    return (
        norm not in _FIELD_LABELS
        and norm not in _FLAT_LABELS
        and norm not in _FLOOR_LABELS
        and norm not in _IGNORED_LABELS
    )


def _find_label_col(type_row: tuple, labels: frozenset[str]) -> int | None:
    for col, cell in enumerate(type_row):
        if _normalise(cell) in labels:
            return col
    return None


def _build_blocks(type_row: tuple, field_row: tuple) -> tuple[ItemBlock, ...]:
    row_len = max(len(type_row), len(field_row))
    type_cols = [c for c in range(len(type_row)) if _is_type_code(type_row[c])]

    blocks: list[ItemBlock] = []
    for i, start in enumerate(type_cols):
        end = type_cols[i + 1] if i + 1 < len(type_cols) else row_len
        fields: list[tuple[str, int]] = []
        for col in range(start, end):
            label = _normalise(field_row[col]) if col < len(field_row) else ""
            model_field = _FIELD_LABELS.get(label)
            if model_field is not None:
                fields.append((model_field, col - start))
        # A type-code candidate with no Height/Width beneath it is not a real
        # measurement block (e.g. a trailing "Batch"/"Total Qty" summary column).
        if fields:
            code = str(type_row[start]).strip()
            blocks.append(ItemBlock(start_col=start, type_code=code, fields=tuple(fields)))
    return blocks


def infer_spec(worksheet: object, mode: ImportMode) -> ReportSpec:
    """Derive a `ReportSpec` from the worksheet's own two header rows."""
    rows = _read_top_rows(worksheet)
    field_idx = _find_field_row_index(rows)
    if field_idx is None or field_idx == 0:
        raise SpreadsheetParseError(
            "Could not find the measurement header row (Height/Width). "
            "Is this the standard report exported from the planner?"
        )
    type_row = rows[field_idx - 1]
    field_row = rows[field_idx]

    flat_col = _find_label_col(type_row, _FLAT_LABELS)
    if flat_col is None:
        raise SpreadsheetParseError(
            "Could not find a 'Flat No.' column in the spreadsheet header."
        )
    floor_col = _find_label_col(type_row, _FLOOR_LABELS)

    blocks = _build_blocks(type_row, field_row)
    if not blocks:
        raise SpreadsheetParseError(
            "Could not find any door/frame type columns in the spreadsheet header."
        )

    kind = _MODE_KIND[mode]
    unknown = sorted({b.type_code for b in blocks if not is_valid_type(kind, b.type_code)})
    if unknown:
        # Accepted, not rejected — the type set is open. Logged so typos are visible.
        logger.warning("%s import: type codes not in catalog: %s", mode.value, ", ".join(unknown))

    return ReportSpec(
        name=_MODE_NAME[mode],
        sheet=getattr(worksheet, "title", ""),
        header_row=field_idx - 1,
        first_data_row=field_idx + 1,
        flat_col=flat_col,
        floor_col=floor_col,
        mode=mode,
        blocks=blocks,
        emit_unmeasured=True,
    )


def _resolve_sheet_name(data: bytes, cfg: ZipGuardConfig) -> str:
    """Pick the sheet to read: the only one, else the first that looks like a report."""
    names = sheet_names(data, cfg)
    if len(names) == 1:
        return names[0]
    for name in names:
        try:
            with open_sheet(data, name, cfg) as worksheet:
                if _find_field_row_index(_read_top_rows(worksheet)) is not None:
                    return name
        except SpreadsheetParseError:
            continue
    if names:
        return names[0]
    raise SpreadsheetParseError("The spreadsheet has no sheets.")


def parse_dynamic(data: bytes, cfg: ZipGuardConfig, mode: ImportMode) -> ParseResult:
    """Infer the layout from the file's headers, then read its rows."""
    sheet = _resolve_sheet_name(data, cfg)
    with open_sheet(data, sheet, cfg) as worksheet:
        spec = infer_spec(worksheet, mode)
        return parse_rows(worksheet, spec)
