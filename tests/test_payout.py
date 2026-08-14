"""Payout maths: pro-rata on completion, unrated types earn nothing, paise are exact."""

from types import SimpleNamespace

from app.domain.enums import ItemKind
from app.domain.payout import DoorAddon, compute_project_payout, door_addon_earning, item_earning


def door(type_code: str, **subtasks: bool) -> SimpleNamespace:
    fields = dict(
        door_fitting=False,
        screw_hardware=False,
        lock_fitting=False,
        other_hardware=False,
        checking_handover=False,
        balance_6m=False,
    )
    fields.update(subtasks)
    return SimpleNamespace(door_type=type_code, **fields)


def frame(type_code: str, **subtasks: bool) -> SimpleNamespace:
    fields = dict(
        jam_1st=False, jam_2nd=False, gasket_machine=False, checking_handover=False, balance_6m=False
    )
    fields.update(subtasks)
    return SimpleNamespace(frame_type=type_code, **fields)


class TestItemEarning:
    def test_pro_rata_on_progress(self):
        # 35 + 15 = 50% installed, ₹500.00 rate -> ₹250.00
        d = door("MD", door_fitting=True, screw_hardware=True)
        earning = item_earning(d, ItemKind.DOOR, rate_paise=50_000)
        assert earning.progress_pct == 50
        assert earning.earned_paise == 25_000

    def test_zero_progress_earns_nothing(self):
        assert item_earning(door("MD"), ItemKind.DOOR, 50_000).earned_paise == 0

    def test_full_progress_earns_full_rate(self):
        d = door(
            "MD",
            door_fitting=True,
            screw_hardware=True,
            lock_fitting=True,
            other_hardware=True,
            checking_handover=True,
            balance_6m=True,
        )
        earning = item_earning(d, ItemKind.DOOR, 50_000)
        assert earning.progress_pct == 100
        assert earning.earned_paise == 50_000

    def test_unrated_item_earns_zero(self):
        assert item_earning(door("MD", door_fitting=True), ItemKind.DOOR, None).earned_paise == 0

    def test_paise_are_floored_not_rounded(self):
        # 30% of 333 paise = 99.9 -> floored to 99, never a fractional paisa.
        f = frame("GT", jam_1st=True)  # 30%
        assert item_earning(f, ItemKind.FRAME, 333).earned_paise == 99


class TestProjectPayout:
    def test_sums_across_items_and_types(self):
        items = [
            (door("MD", door_fitting=True, screw_hardware=True, lock_fitting=True, other_hardware=True), ItemKind.DOOR),  # 80%
            (frame("GT", jam_1st=True), ItemKind.FRAME),  # 30%
        ]
        rates = {(ItemKind.DOOR, "MD"): 100_000, (ItemKind.FRAME, "GT"): 50_000}
        result = compute_project_payout(items, rates)
        # door 80% of 1000 = 800 ; frame 30% of 500 = 150 ; total 950 rupees
        assert result.total_paise == 80_000 + 15_000
        assert result.unrated == []

    def test_only_progressed_unrated_types_are_surfaced(self):
        items = [
            (door("MD", door_fitting=True), ItemKind.DOOR),  # 35%, unpriced -> flagged
            (door("CT"), ItemKind.DOOR),  # 0% progress, unpriced -> NOT flagged
        ]
        result = compute_project_payout(items, {})
        assert result.total_paise == 0
        assert [(u.kind, u.type_code) for u in result.unrated] == [(ItemKind.DOOR, "MD")]

    def test_same_code_priced_for_one_kind_only(self):
        # MD door priced, MD frame not: only the frame is flagged, qualified by kind.
        items = [
            (door("MD", door_fitting=True), ItemKind.DOOR),  # priced
            (frame("MD", jam_1st=True), ItemKind.FRAME),  # unpriced, has progress
        ]
        result = compute_project_payout(items, {(ItemKind.DOOR, "MD"): 100_000})
        assert [(u.kind, u.type_code) for u in result.unrated] == [(ItemKind.FRAME, "MD")]

    def test_line_total_equals_sum_of_its_items(self):
        # Two MD doors at 50%, rate 333 paise: each floors to 166, line = 332.
        items = [
            (door("MD", door_fitting=True, screw_hardware=True), ItemKind.DOOR),
            (door("MD", door_fitting=True, screw_hardware=True), ItemKind.DOOR),
        ]
        result = compute_project_payout(items, {(ItemKind.DOOR, "MD"): 333})
        line = next(line_item for line_item in result.lines if line_item.type_code == "MD")
        assert line.item_count == 2
        assert line.earned_paise == 166 + 166
        assert result.total_paise == line.earned_paise

    def test_empty_project_is_zero(self):
        result = compute_project_payout([], {})
        assert result.total_paise == 0
        assert result.lines == []
        assert result.unrated == []


class TestDoorAddonEarning:
    def test_no_addon_earns_nothing_extra(self):
        assert door_addon_earning(door("MD"), None) == (0, 0)

    def test_mortise_earns_at_lock_fitting_not_flatly(self):
        addon = DoorAddon(
            has_polish=False, polish_price_paise=None,
            has_mortise=True, mortise_price_paise=10_000,
        )
        # Door fitting done but lock_fitting not: mortise add-on earns 0.
        assert door_addon_earning(door("MD", door_fitting=True), addon) == (0, 0)
        # lock_fitting done: 80% of the mortise price.
        mortise, polish = door_addon_earning(door("MD", lock_fitting=True), addon)
        assert (mortise, polish) == (8_000, 0)

    def test_mortise_reaches_full_price_with_handover_and_retention(self):
        addon = DoorAddon(
            has_polish=False, polish_price_paise=None,
            has_mortise=True, mortise_price_paise=10_000,
        )
        d = door("MD", lock_fitting=True, checking_handover=True, balance_6m=True)
        assert door_addon_earning(d, addon) == (10_000, 0)

    def test_polish_earns_across_its_own_three_coats(self):
        addon = DoorAddon(
            has_polish=True, polish_price_paise=20_000,
            has_mortise=False, mortise_price_paise=None,
        )
        d = door("MD", polish_filler_coat=True, polish_second_coat=True)  # 40% of 80%
        mortise, polish = door_addon_earning(d, addon)
        assert (mortise, polish) == (0, 8_000)  # 40% of 20,000

    def test_polish_reaches_full_price_with_handover_and_retention(self):
        addon = DoorAddon(
            has_polish=True, polish_price_paise=20_000,
            has_mortise=False, mortise_price_paise=None,
        )
        d = door(
            "MD", polish_filler_coat=True, polish_second_coat=True, polish_final_coat=True,
            checking_handover=True, balance_6m=True,
        )
        assert door_addon_earning(d, addon) == (0, 20_000)

    def test_selected_but_unpriced_addon_earns_nothing(self):
        addon = DoorAddon(
            has_polish=True, polish_price_paise=None, has_mortise=True, mortise_price_paise=None
        )
        d = door(
            "MD", lock_fitting=True, polish_filler_coat=True, polish_second_coat=True,
            polish_final_coat=True,
        )
        assert door_addon_earning(d, addon) == (0, 0)


class TestProjectPayoutWithDoorAddons:
    def test_addons_are_additive_on_top_of_the_base_rate(self):
        # Base door_fitting(35) + lock_fitting(15) = 50% of 100,000 = 50,000;
        # mortise 80% of 10,000 = 8,000 (lock_fitting alone earns its 80%
        # share); total 58,000.
        d = door("MD", door_fitting=True, lock_fitting=True)
        addons = {
            "MD": DoorAddon(
                has_polish=False, polish_price_paise=None,
                has_mortise=True, mortise_price_paise=10_000,
            )
        }
        result = compute_project_payout(
            [(d, ItemKind.DOOR)], {(ItemKind.DOOR, "MD"): 100_000}, addons
        )
        line = result.lines[0]
        assert line.earned_paise == 50_000 + 8_000
        assert line.mortise_earned_paise == 8_000
        assert line.polish_earned_paise == 0
        assert result.total_paise == 50_000 + 8_000

    def test_frame_items_ignore_door_addons_map(self):
        f = frame("MD", jam_1st=True)  # 30%
        addons = {
            "MD": DoorAddon(
                has_polish=True, polish_price_paise=10_000, has_mortise=False, mortise_price_paise=None
            )
        }
        result = compute_project_payout(
            [(f, ItemKind.FRAME)], {(ItemKind.FRAME, "MD"): 50_000}, addons
        )
        assert result.total_paise == 15_000  # unaffected by the door-keyed addon

    def test_unpriced_addon_is_flagged(self):
        addons = {
            "MD": DoorAddon(
                has_polish=True, polish_price_paise=None, has_mortise=True, mortise_price_paise=5_000
            )
        }
        result = compute_project_payout([], {}, addons)
        assert len(result.unpriced_addons) == 1
        flagged = result.unpriced_addons[0]
        assert flagged.type_code == "MD"
        assert flagged.missing_polish_price is True
        assert flagged.missing_mortise_price is False

    def test_fully_priced_addon_is_not_flagged(self):
        addons = {
            "MD": DoorAddon(
                has_polish=True, polish_price_paise=5_000, has_mortise=False, mortise_price_paise=None
            )
        }
        result = compute_project_payout([], {}, addons)
        assert result.unpriced_addons == []
