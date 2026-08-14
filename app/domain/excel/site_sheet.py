"""Header-driven reader for the "site sheet" — the offline round-trip format.

One row per item, same shape family as `long.py` (columns found by header label,
wherever they sit), extended with the columns the offline field app needs:
Height/Width/Wall Width (measurements), this kind's classification column
("Opening Side" for doors, "Frame Style" for frames), two free-text flag
columns — "Builder Flag" and "Carpenter Flag" (the same issue flags
`item_service.update_pending_reasons` sets, one per trade) — and one boolean
column per installation sub-task label. `Dispatched On` is read for reference
only — it is never written back by `site_import_service`, dispatch stays
office-controlled.

A column that is entirely absent from the sheet is left out of every row's
`dimensions`/`checklist` dict, distinct from a column present but blank on a
given row (which means "no value for this item"). This lets the importer tell
"the sheet doesn't track this field" apart from "clear this field". Each flag
is a single scalar column rather than a dict, so that same distinction is
carried at the result level via `has_builder_flag_column`/
`has_carpenter_flag_column`: a blank cell in a present column means "clear
that flag", but the column being absent altogether must leave that item's
flag untouched.
"""

import contextlib
import re
from dataclasses import dataclass, field

from app.core.exceptions import SpreadsheetParseError
from app.domain.enums import ItemKind
from app.domain.excel.reader import ZipGuardConfig, open_sheet, sheet_names
from app.domain.installation import site_sheet_subtasks
from app.domain.numbering import InvalidFlatNumberError, floor_from_flat, normalise_flat_number

_HEADER_SCAN_ROWS = 8

_FLAT_LABELS = frozenset({"flatno", "flatnos", "flatnumber", "flatnumbers"})
_FLOOR_LABELS = frozenset({"floorno", "floornumber"})
_TYPE_LABELS = frozenset({"door", "doortype", "frame", "frametype", "type", "itemtype"})
_BUILDER_FLAG_LABELS = frozenset(
    {"flag", "issue", "pendingreason", "flagreason", "flagissue", "builderflag"}
)
_CARPENTER_FLAG_LABELS = frozenset({"carpenterflag", "carpenterissue", "carpenterflagreason"})
# `Dispatched On` is exported for reference but intentionally has no column
# lookup here: dispatch stays office-controlled, this parser never reads it.
_DIMENSION_LABELS: dict[str, str] = {
    "height": "height",
    "width": "width",
    "wallwidth": "wall_width",
}

# The per-kind classification column captured with the measurement. Values are
# matched loosely (the field app writes the display label, a human might type
# "L") and mapped back onto the stored enum values.
_OPENING_SIDE_LABELS = frozenset({"openingside", "opening", "swing", "doorswing"})
_FRAME_STYLE_LABELS = frozenset({"framestyle", "frameconstruction", "framestandard"})
_OPENING_SIDE_VALUES: dict[str, str] = {"left": "left", "l": "left", "right": "right", "r": "right"}
_FRAME_STYLE_VALUES: dict[str, str] = {
    "standard": "standard",
    "walltowall": "wall_to_wall",
    "wall2wall": "wall_to_wall",
    "walltowallframe": "wall_to_wall",
    "half": "half",
    "halfframe": "half",
}
# kind -> (header labels, value map, the SiteRow/model field it fills).
_CLASSIFICATION: dict[ItemKind, tuple[frozenset[str], dict[str, str], str]] = {
    ItemKind.DOOR: (_OPENING_SIDE_LABELS, _OPENING_SIDE_VALUES, "opening_side"),
    ItemKind.FRAME: (_FRAME_STYLE_LABELS, _FRAME_STYLE_VALUES, "frame_style"),
}


@dataclass(frozen=True)
class SiteRow:
    row_index: int
    flat_number: str
    floor_number: str
    type_code: str
    dimensions: dict[str, float]
    checklist: dict[str, bool]
    classification: dict[str, str] = field(default_factory=dict)
    """This kind's classification field, if the sheet carried a readable value:
    `opening_side` for doors, `frame_style` for frames. Empty when the column
    is absent *or* blank — unlike the flags, a blank cell here is "no value
    from the field", never "clear it": nobody unsets a door's swing by
    leaving a cell empty, and the offline app cannot know what the office
    already recorded."""
    flag_reason_builder: str | None = None
    """Only meaningful when the parent `SiteResult.has_builder_flag_column` is
    True — None then means the cell was blank, i.e. "no issue"/"clear the flag"."""
    flag_reason_carpenter: str | None = None
    """Only meaningful when the parent `SiteResult.has_carpenter_flag_column`
    is True — same blank/absent distinction as the builder flag."""


@dataclass(frozen=True)
class SiteWarning:
    row_index: int
    reason: str


@dataclass
class SiteResult:
    rows: list[SiteRow] = field(default_factory=list)
    warnings: list[SiteWarning] = field(default_factory=list)
    has_builder_flag_column: bool = False
    has_carpenter_flag_column: bool = False


def _normalise(value: object) -> str:
    if value is None:
        return ""
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def _cell(row: tuple, index: int | None) -> object:
    if index is None or index >= len(row):
        return None
    return row[index]


def _find_col(header: tuple, labels: frozenset[str]) -> int | None:
    for col, cell in enumerate(header):
        if _normalise(cell) in labels:
            return col
    return None


def _is_header(row: tuple) -> bool:
    return _find_col(row, _FLAT_LABELS) is not None and _find_col(row, _TYPE_LABELS) is not None


def _subtask_columns(header: tuple, kind: ItemKind) -> dict[str, int]:
    """subtask field -> column index, matched by the subtask's display label.

    Doors include the three polish coats — conditional per type on the rate
    card, but always present as columns; see installation.site_sheet_subtasks.
    """
    label_to_field = {_normalise(t.label): t.field for t in site_sheet_subtasks(kind)}
    columns: dict[str, int] = {}
    for col, cell in enumerate(header):
        norm = _normalise(cell)
        field_name = label_to_field.get(norm)
        if field_name is not None:
            columns[field_name] = col
    return columns


def _dimension_columns(header: tuple) -> dict[str, int]:
    columns: dict[str, int] = {}
    for col, cell in enumerate(header):
        attr = _DIMENSION_LABELS.get(_normalise(cell))
        if attr is not None:
            columns[attr] = col
    return columns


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


_TRUE_VALUES = frozenset({"true", "yes", "y", "1", "done"})
_FALSE_VALUES = frozenset({"false", "no", "n", "0"})


def _as_bool(value: object) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text == "":
        return None
    if text in _TRUE_VALUES:
        return True
    if text in _FALSE_VALUES:
        return False
    return None


def _read_top_rows(worksheet: object) -> list[tuple]:
    return list(
        worksheet.iter_rows(  # type: ignore[attr-defined]
            min_row=1, max_row=_HEADER_SCAN_ROWS, values_only=True
        )
    )


def _resolve_sheet_name(data: bytes, cfg: ZipGuardConfig) -> str:
    names = sheet_names(data, cfg)
    if len(names) == 1:
        return names[0]
    for name in names:
        try:
            with open_sheet(data, name, cfg) as worksheet:
                if any(_is_header(r) for r in _read_top_rows(worksheet)):
                    return name
        except SpreadsheetParseError:
            continue
    if names:
        return names[0]
    raise SpreadsheetParseError("The spreadsheet has no sheets.")


def parse_site_sheet(data: bytes, cfg: ZipGuardConfig, kind: ItemKind) -> SiteResult:
    """Read a site sheet: one row per item, columns resolved by header label."""
    sheet = _resolve_sheet_name(data, cfg)
    result = SiteResult()

    with open_sheet(data, sheet, cfg) as worksheet:
        rows = _read_top_rows(worksheet)
        header_idx = next((i for i, r in enumerate(rows) if _is_header(r)), None)
        if header_idx is None:
            raise SpreadsheetParseError(
                "Could not find a header row with a 'Flat No.' and a type column. "
                "Is this a site sheet exported from the app?"
            )
        header = rows[header_idx]
        flat_col = _find_col(header, _FLAT_LABELS)
        type_col = _find_col(header, _TYPE_LABELS)
        floor_col = _find_col(header, _FLOOR_LABELS)
        builder_flag_col = _find_col(header, _BUILDER_FLAG_LABELS)
        carpenter_flag_col = _find_col(header, _CARPENTER_FLAG_LABELS)
        class_labels, class_values, class_field = _CLASSIFICATION[kind]
        class_col = _find_col(header, class_labels)
        dim_cols = _dimension_columns(header)
        checklist_cols = _subtask_columns(header, kind)
        result.has_builder_flag_column = builder_flag_col is not None
        result.has_carpenter_flag_column = carpenter_flag_col is not None

        for offset, raw_row in enumerate(
            worksheet.iter_rows(min_row=header_idx + 2, values_only=True)  # type: ignore[attr-defined]
        ):
            row_index = header_idx + 1 + offset
            raw_flat = _cell(raw_row, flat_col)
            raw_type = _cell(raw_row, type_col)
            if raw_flat is None or str(raw_flat).strip() == "":
                continue
            type_code = str(raw_type).strip() if raw_type is not None else ""
            if type_code == "":
                result.warnings.append(SiteWarning(row_index, "Row has no type; skipped."))
                continue

            try:
                flat_number = normalise_flat_number(raw_flat)
            except InvalidFlatNumberError as exc:
                result.warnings.append(SiteWarning(row_index, str(exc)))
                continue

            floor_number = floor_from_flat(flat_number)
            raw_floor = _cell(raw_row, floor_col)
            if raw_floor is not None and str(raw_floor).strip() != "":
                with contextlib.suppress(InvalidFlatNumberError):
                    floor_number = normalise_flat_number(raw_floor)

            dimensions = {
                attr: value
                for attr, col in dim_cols.items()
                if (value := _as_number(_cell(raw_row, col))) is not None
            }
            checklist = {
                field_name: value
                for field_name, col in checklist_cols.items()
                if (value := _as_bool(_cell(raw_row, col))) is not None
            }
            classification: dict[str, str] = {}
            raw_class = _normalise(_cell(raw_row, class_col))
            if raw_class:
                value = class_values.get(raw_class)
                if value is None:
                    result.warnings.append(
                        SiteWarning(
                            row_index,
                            f"Unrecognised {class_field.replace('_', ' ')} "
                            f"{str(_cell(raw_row, class_col)).strip()!r}; left unchanged.",
                        )
                    )
                else:
                    classification[class_field] = value

            raw_builder_flag = _cell(raw_row, builder_flag_col)
            flag_reason_builder = (
                str(raw_builder_flag).strip() if raw_builder_flag is not None else None
            )
            raw_carpenter_flag = _cell(raw_row, carpenter_flag_col)
            flag_reason_carpenter = (
                str(raw_carpenter_flag).strip() if raw_carpenter_flag is not None else None
            )

            result.rows.append(
                SiteRow(
                    row_index=row_index,
                    flat_number=flat_number,
                    floor_number=floor_number,
                    type_code=type_code,
                    dimensions=dimensions,
                    checklist=checklist,
                    classification=classification,
                    flag_reason_builder=flag_reason_builder or None,
                    flag_reason_carpenter=flag_reason_carpenter or None,
                )
            )

    return result
