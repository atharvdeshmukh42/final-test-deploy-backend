"""Parsing behaviour of the two live engines.

`parse_long` reads the normalised one-row-per-item sheet (dispatch); `parse_dynamic`
reads the wide, header-driven layout. The positional path is gone, so the generic
row/guard behaviour is exercised through these instead.
"""

import io
import zipfile
from datetime import date

import openpyxl
import pytest

from app.core.exceptions import SpreadsheetParseError
from app.domain.excel.dynamic import parse_dynamic
from app.domain.excel.long import parse_long
from app.domain.excel.spec import ImportMode

# A minimal valid wide sheet: a type-code row over a Height/Width field row.
_WIDE_TYPES = ["Floor no.", "Flat No.", "MD", None, "CB", None]
_WIDE_FIELDS = [None, None, "Height", "Width", "Height", "Width"]
# Stride-3 variant carrying a Qty column under each type.
_WIDE3_TYPES = ["Floor no.", "Flat No.", "MD", None, None]
_WIDE3_FIELDS = [None, None, "Height", "Width", "Qty"]

_DISPATCH_HEADER = ["Sr.no", "Flat No", "Door", "Height", "Width", "Qty", "Date"]


def _xlsx(rows: list[list]) -> bytes:
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    for row in rows:
        worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class TestLongReader:
    def test_reads_type_flat_and_date(self, guard_config):
        data = _xlsx([_DISPATCH_HEADER, [1, "101", "MD", 2100, 900, 1, date(2026, 8, 1)]])
        result = parse_long(data, guard_config)
        assert len(result.rows) == 1
        row = result.rows[0]
        assert (row.flat_number, row.floor_number, row.type_code) == ("101", "1", "MD")
        assert row.dispatched_on == date(2026, 8, 1)

    def test_parses_a_string_date(self, guard_config):
        data = _xlsx([_DISPATCH_HEADER, [1, "101", "MD", None, None, 1, "01-08-2026"]])
        assert parse_long(data, guard_config).rows[0].dispatched_on == date(2026, 8, 1)

    def test_missing_date_column_yields_none(self, guard_config):
        data = _xlsx([_DISPATCH_HEADER[:-1], [1, "101", "MD", None, None, 1]])
        assert parse_long(data, guard_config).rows[0].dispatched_on is None

    def test_explicit_floor_column_wins_over_derivation(self, guard_config):
        data = _xlsx([["Sr.no", "Floor No", "Flat No", "Door"], [1, 5, 205, "MD"]])
        assert parse_long(data, guard_config).rows[0].floor_number == "5"

    def test_bad_flat_number_is_warned_not_dropped(self, guard_config):
        data = _xlsx([_DISPATCH_HEADER, [1, "A-101", "MD", None, None, 1, None]])
        result = parse_long(data, guard_config)
        assert result.rows == []
        assert len(result.warnings) == 1 and "not numeric" in result.warnings[0].reason

    def test_row_without_a_type_is_warned(self, guard_config):
        data = _xlsx([_DISPATCH_HEADER, [1, "101", None, None, None, 1, None]])
        result = parse_long(data, guard_config)
        assert result.rows == [] and len(result.warnings) == 1

    def test_header_without_flat_and_type_is_rejected(self, guard_config):
        data = _xlsx([["Sr.no", "Height", "Width"], [1, 2100, 900]])
        with pytest.raises(SpreadsheetParseError):
            parse_long(data, guard_config)


class TestWideParseBehaviour:
    def test_non_numeric_flat_number_is_warned_not_silently_skipped(self, guard_config):
        data = _xlsx([_WIDE_TYPES, _WIDE_FIELDS, ["1", "A-101", 2100, 900, None, None]])
        result = parse_dynamic(data, guard_config, ImportMode.CREATE_DOORS)
        assert result.rows == []
        assert result.rows_skipped == 1 and "not numeric" in result.warnings[0].reason

    def test_blank_flat_cell_is_skipped_without_warning(self, guard_config):
        data = _xlsx([_WIDE_TYPES, _WIDE_FIELDS, [None, None, None, None, None, None]])
        result = parse_dynamic(data, guard_config, ImportMode.CREATE_DOORS)
        assert result.rows == [] and result.warnings == []

    def test_zero_quantity_block_creates_no_item(self, guard_config):
        data = _xlsx([_WIDE3_TYPES, _WIDE3_FIELDS, ["1", 101, 2100, 900, 0]])
        result = parse_dynamic(data, guard_config, ImportMode.CREATE_DOORS)
        assert result.rows == []

    def test_row_shorter_than_header_does_not_raise(self, guard_config):
        data = _xlsx([_WIDE_TYPES, _WIDE_FIELDS, ["1", 101, 2100, 900]])
        result = parse_dynamic(data, guard_config, ImportMode.CREATE_DOORS)
        assert len(result.rows) == 1
        assert "MD" in {item.type_code for item in result.rows[0].items}


class TestZipGuards:
    def test_not_a_zip_is_rejected(self, guard_config):
        with pytest.raises(SpreadsheetParseError):
            parse_dynamic(b"this is not a spreadsheet", guard_config, ImportMode.CREATE_DOORS)

    def test_external_links_are_rejected(self, planner_building_bytes, guard_config):
        src = zipfile.ZipFile(io.BytesIO(planner_building_bytes))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as out:
            for info in src.infolist():
                out.writestr(info, src.read(info.filename))
            out.writestr("xl/externalLinks/externalLink1.xml", "<x/>")
        with pytest.raises(SpreadsheetParseError, match="external links"):
            parse_dynamic(buffer.getvalue(), guard_config, ImportMode.CREATE_DOORS)
