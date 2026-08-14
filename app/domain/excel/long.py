"""Header-driven reader for the normalised "long" report layout.

One row per item, with an explicit type column (`Door` / `Door Type` / `Frame` /
`Type`), used by the dispatch import — and, being the same shape, by the Type-2
export templates. Contrast with `dynamic.py`, which reads the *wide* layout (a
block of columns per type).

Columns are found by their header label, wherever they sit:
`Flat No`, the type column, an optional `Floor No`, and an optional `Date`
(the dispatch date). Everything is matched on normalised labels, so spacing,
case and punctuation in the header do not matter.
"""

import contextlib
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from app.core.exceptions import SpreadsheetParseError
from app.domain.excel.reader import ZipGuardConfig, open_sheet, sheet_names
from app.domain.numbering import InvalidFlatNumberError, floor_from_flat, normalise_flat_number

logger = logging.getLogger(__name__)

_HEADER_SCAN_ROWS = 8

_FLAT_LABELS = frozenset({"flatno", "flatnos", "flatnumber", "flatnumbers"})
_FLOOR_LABELS = frozenset({"floorno", "floornumber"})
_TYPE_LABELS = frozenset({"door", "doortype", "frame", "frametype", "type", "itemtype"})
_DATE_LABELS = frozenset(
    {"date", "dispatchdate", "dispatcheddate", "dispatchedate", "dispatchedon", "dispatch"}
)

_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%d-%b-%Y", "%d %b %Y")


@dataclass(frozen=True)
class LongRow:
    row_index: int
    flat_number: str
    floor_number: str
    type_code: str
    dispatched_on: date | None


@dataclass(frozen=True)
class LongWarning:
    row_index: int
    reason: str


@dataclass
class LongResult:
    rows: list[LongRow] = field(default_factory=list)
    warnings: list[LongWarning] = field(default_factory=list)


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
    """A header row is the one carrying both a flat column and a type column."""
    return _find_col(row, _FLAT_LABELS) is not None and _find_col(row, _TYPE_LABELS) is not None


def _parse_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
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


def parse_long(data: bytes, cfg: ZipGuardConfig) -> LongResult:
    """Read a normalised one-row-per-item sheet, resolving columns by header label."""
    sheet = _resolve_sheet_name(data, cfg)
    result = LongResult()

    with open_sheet(data, sheet, cfg) as worksheet:
        rows = _read_top_rows(worksheet)
        header_idx = next((i for i, r in enumerate(rows) if _is_header(r)), None)
        if header_idx is None:
            raise SpreadsheetParseError(
                "Could not find a header row with a 'Flat No.' and a type column. "
                "Is this the standard dispatch sheet?"
            )
        header = rows[header_idx]
        flat_col = _find_col(header, _FLAT_LABELS)
        type_col = _find_col(header, _TYPE_LABELS)
        floor_col = _find_col(header, _FLOOR_LABELS)
        date_col = _find_col(header, _DATE_LABELS)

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
                result.warnings.append(LongWarning(row_index, "Row has no type; skipped."))
                continue

            try:
                flat_number = normalise_flat_number(raw_flat)
            except InvalidFlatNumberError as exc:
                result.warnings.append(LongWarning(row_index, str(exc)))
                continue

            floor_number = floor_from_flat(flat_number)
            raw_floor = _cell(raw_row, floor_col)
            if raw_floor is not None and str(raw_floor).strip() != "":
                with contextlib.suppress(InvalidFlatNumberError):
                    floor_number = normalise_flat_number(raw_floor)

            result.rows.append(
                LongRow(
                    row_index=row_index,
                    flat_number=flat_number,
                    floor_number=floor_number,
                    type_code=type_code,
                    dispatched_on=_parse_date(_cell(raw_row, date_col)),
                )
            )

    return result
