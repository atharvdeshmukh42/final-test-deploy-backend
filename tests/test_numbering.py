import pytest

from app.domain.numbering import InvalidFlatNumberError, floor_from_flat, normalise_flat_number


class TestFloorFromFlat:
    @pytest.mark.parametrize(
        ("flat", "floor"),
        [("101", "1"), ("110", "1"), ("205", "2"), ("1001", "10"), ("2205", "22"), ("12", "1"),
         ("5", "1")],
    )
    def test_floor_is_everything_but_the_last_two_digits(self, flat, floor):
        assert floor_from_flat(flat) == floor

    def test_non_numeric_is_rejected(self):
        with pytest.raises(InvalidFlatNumberError):
            floor_from_flat("A-101")


class TestNormaliseFlatNumber:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [(101, "101"), (101.0, "101"), ("101", "101"), ("  101  ", "101"), ("101.0", "101")],
    )
    def test_coerces_spreadsheet_cells(self, raw, expected):
        assert normalise_flat_number(raw) == expected

    @pytest.mark.parametrize("raw", [None, "", "   ", "A-101", "abc", 0, -5, True, 101.5])
    def test_rejects_unusable_values(self, raw):
        with pytest.raises(InvalidFlatNumberError):
            normalise_flat_number(raw)
