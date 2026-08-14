"""Header-driven parsing of the planner's real exports.

These files defeated the old positional importer: the sheet is named after the
order number, the columns are only the types selected for the project, the stride
varies, and 'N.A' marks a type that does not exist for a given flat.
"""

import io

import pytest
from openpyxl import Workbook

from app.core.exceptions import SpreadsheetParseError
from app.domain.excel.dynamic import parse_dynamic
from app.domain.excel.spec import ImportMode


def _xlsx(rows: list[list]) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    for row in rows:
        worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _by_flat(result):
    return {row.flat_number: {item.type_code for item in row.items} for row in result.rows}


class TestDynamicBuildingPlan:
    def test_stride_two_doors_with_na_gaps(self, planner_building_bytes, guard_config):
        result = parse_dynamic(planner_building_bytes, guard_config, ImportMode.CREATE_DOORS)

        by_flat = _by_flat(result)
        # 90 flats: the '01/02/03' flats carry 7 door types, the '04/05/06' flats 5.
        assert len(by_flat) == 90
        assert by_flat["101"] == {"MD", "MB", "CB", "GB", "MT", "CT", "GT"}
        # A 5-door flat: GB and GT are 'N.A' for it, so no record is created.
        assert by_flat["104"] == {"MD", "MB", "CB", "MT", "CT"}
        assert "GB" not in by_flat["104"]
        assert "GT" not in by_flat["104"]

    def test_reads_explicit_floor_column(self, planner_building_bytes, guard_config):
        result = parse_dynamic(planner_building_bytes, guard_config, ImportMode.CREATE_DOORS)
        floors = {row.flat_number: row.floor_number for row in result.rows}
        assert floors["101"] == "1"
        assert floors["1501"] == "15"

    def test_stride_three_with_qty_and_novel_codes(
        self, planner_building_qty_bytes, guard_config
    ):
        result = parse_dynamic(planner_building_qty_bytes, guard_config, ImportMode.CREATE_DOORS)
        codes = {item.type_code for row in result.rows for item in row.items}
        # Codes the fixed catalog never listed are accepted, not rejected.
        assert {"MB2", "MB3", "MT2", "MT3"} <= codes
        # A measured door carries its height and width.
        measured = next(
            item
            for row in result.rows
            for item in row.items
            if "height" in item.values and item.type_code == "MD"
        )
        assert measured.values["height"] > 0 and measured.values["width"] > 0


class TestDynamicFrameReport:
    def test_frames_carry_wall_width_and_na_gaps(self, planner_frame_bytes, guard_config):
        result = parse_dynamic(planner_frame_bytes, guard_config, ImportMode.CREATE_FRAMES)

        by_flat = _by_flat(result)
        # Floor 1 flats have only MB; floors 2+ have MB and CB (CB is 'N.A' on floor 1).
        assert by_flat["101"] == {"MB"}
        assert by_flat["201"] == {"MB", "CB"}
        # The frame blocks expose the wall_width field, unique to frames.
        fields = {k for row in result.rows for item in row.items for k in item.values}
        assert fields <= {"wall_width", "height", "width"}


class TestDynamicErrors:
    def test_missing_flat_column_is_rejected(self, guard_config):
        # A field-label row is present but there is no 'Flat No.' column, so
        # inference fails loudly rather than guessing which column holds the flat.
        data = _xlsx(
            [
                ["Building", "-", "Sales Order No.", "SON-X", "Unit", "mm"],
                ["Sr.No", "MD", None, "CB", None],
                [None, "Height", "Width", "Height", "Width"],
                [1, 2000, 900, 2000, 850],
            ]
        )
        with pytest.raises(SpreadsheetParseError, match="Flat No."):
            parse_dynamic(data, guard_config, ImportMode.CREATE_DOORS)

    def test_missing_field_header_is_rejected(self, guard_config):
        # No Height/Width row at all: not a recognisable report layout.
        data = _xlsx([["Flat No.", "MD", "CB"], [101, 1, 1]])
        with pytest.raises(SpreadsheetParseError):
            parse_dynamic(data, guard_config, ImportMode.CREATE_DOORS)
