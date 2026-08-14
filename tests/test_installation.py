import itertools
from types import SimpleNamespace

import pytest

from app.domain.enums import ItemKind, ItemStage, ItemStatus, Phase
from app.domain.installation import (
    DOOR_SUBTASKS,
    FRAME_SUBTASKS,
    PHASE1_TOTAL,
    POLISH_SUBTASKS,
    SUBTASKS_BY_KIND,
    derive_status,
    install_pct,
    is_measured,
    item_stage,
    mortise_progress_pct,
    polish_handover_blocked,
    polish_progress_pct,
    progress_pct,
)


def _item(kind: ItemKind, flags: tuple[bool, ...]):
    tasks = SUBTASKS_BY_KIND[kind]
    return SimpleNamespace(**{t.field: v for t, v in zip(tasks, flags, strict=True)})


def _all_combinations(kind: ItemKind):
    return itertools.product([False, True], repeat=len(SUBTASKS_BY_KIND[kind]))


class TestWeights:
    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_weights_sum_to_100(self, kind):
        assert sum(t.weight for t in SUBTASKS_BY_KIND[kind]) == 100

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_phase1_weights_sum_to_80(self, kind):
        phase1 = [t for t in SUBTASKS_BY_KIND[kind] if t.group == "phase1"]
        assert sum(t.weight for t in phase1) == PHASE1_TOTAL

    def test_door_weights_match_the_documented_business_rule(self):
        assert [(t.field, t.weight) for t in DOOR_SUBTASKS] == [
            ("door_fitting", 35),
            ("screw_hardware", 15),
            ("lock_fitting", 15),
            ("other_hardware", 15),
            ("checking_handover", 10),
            ("balance_6m", 10),
        ]

    def test_frame_weights_match_the_documented_business_rule(self):
        assert [(t.field, t.weight) for t in FRAME_SUBTASKS] == [
            ("jam_1st", 30),
            ("jam_2nd", 40),
            ("gasket_machine", 10),
            ("checking_handover", 10),
            ("balance_6m", 10),
        ]


class TestStateMachineExhaustively:
    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_progress_equals_sum_of_completed_weights(self, kind):
        tasks = SUBTASKS_BY_KIND[kind]
        for flags in _all_combinations(kind):
            expected = sum(t.weight for t, done in zip(tasks, flags, strict=True) if done)
            assert progress_pct(_item(kind, flags), kind) == expected

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_installed_exactly_when_every_phase1_task_is_done(self, kind):
        tasks = SUBTASKS_BY_KIND[kind]
        for flags in _all_combinations(kind):
            item = _item(kind, flags)
            phase1_done = all(
                done for t, done in zip(tasks, flags, strict=True) if t.group == "phase1"
            )
            reached = derive_status(item, kind) in {ItemStatus.INSTALLED, ItemStatus.CHECKED_DONE}
            assert reached is phase1_done

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_reaching_80_percent_does_not_by_itself_mean_installed(self, kind):
        """Weight can reach 80 via phase-2 tasks while an install step is outstanding."""
        tasks = SUBTASKS_BY_KIND[kind]
        offenders = [
            flags
            for flags in _all_combinations(kind)
            if progress_pct(_item(kind, flags), kind) >= PHASE1_TOTAL
            and not all(d for t, d in zip(tasks, flags, strict=True) if t.group == "phase1")
        ]
        assert offenders, "expected at least one such combination"
        for flags in offenders:
            assert derive_status(_item(kind, flags), kind) is ItemStatus.IN_PROGRESS

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_all_ticked_is_checked_done_at_100(self, kind):
        flags = tuple([True] * len(SUBTASKS_BY_KIND[kind]))
        item = _item(kind, flags)
        assert progress_pct(item, kind) == 100
        assert derive_status(item, kind) is ItemStatus.CHECKED_DONE

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_none_ticked_is_pending_at_zero(self, kind):
        flags = tuple([False] * len(SUBTASKS_BY_KIND[kind]))
        item = _item(kind, flags)
        assert progress_pct(item, kind) == 0
        assert derive_status(item, kind) is ItemStatus.PENDING

    def test_phase1_complete_alone_is_installed(self):
        item = _item(ItemKind.FRAME, (True, True, True, False, False))
        assert progress_pct(item, ItemKind.FRAME) == PHASE1_TOTAL
        assert derive_status(item, ItemKind.FRAME) is ItemStatus.INSTALLED

    def test_partial_progress_is_in_progress(self):
        item = _item(ItemKind.FRAME, (True, False, False, False, False))
        assert derive_status(item, ItemKind.FRAME) is ItemStatus.IN_PROGRESS

    def test_phase2_without_phase1_is_only_in_progress(self):
        item = _item(ItemKind.FRAME, (False, False, False, True, True))
        assert progress_pct(item, ItemKind.FRAME) == 20
        assert derive_status(item, ItemKind.FRAME) is ItemStatus.IN_PROGRESS


class TestDeliveryIsIndependentOfInstallation:
    """The prototype reset status to Pending, clobbering a recorded delivery."""

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_unticking_last_subtask_preserves_delivered(self, kind):
        flags = tuple([False] * len(SUBTASKS_BY_KIND[kind]))
        item = _item(kind, flags)
        assert derive_status(item, kind, current=ItemStatus.DELIVERED) is ItemStatus.DELIVERED

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_progress_still_overrides_delivered(self, kind):
        tasks = SUBTASKS_BY_KIND[kind]
        flags = tuple(t.group == "phase1" for t in tasks)
        item = _item(kind, flags)
        assert derive_status(item, kind, current=ItemStatus.DELIVERED) is ItemStatus.INSTALLED


class TestInstallPct:
    """install_pct is fitting-only: it must hit 100 the moment phase-1 is done,
    regardless of handover — that decoupling is the whole point of the field."""

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_zero_when_nothing_ticked(self, kind):
        flags = tuple([False] * len(SUBTASKS_BY_KIND[kind]))
        assert install_pct(_item(kind, flags), kind) == 0

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_100_the_moment_phase1_is_done_even_without_handover(self, kind):
        tasks = SUBTASKS_BY_KIND[kind]
        flags = tuple(t.group == "phase1" for t in tasks)  # phase-1 only, nothing else
        item = _item(kind, flags)
        assert install_pct(item, kind) == 100
        assert progress_pct(item, kind) == PHASE1_TOTAL  # the payout number is unaffected

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_handover_and_retention_never_move_it_past_100(self, kind):
        flags = tuple([True] * len(SUBTASKS_BY_KIND[kind]))  # everything, including handover
        assert install_pct(_item(kind, flags), kind) == 100

    def test_partial_phase1_is_proportional(self):
        # jam_1st (30) done out of an 80-weight phase-1 total -> 30/80 = 37.5 -> 38
        item = _item(ItemKind.FRAME, (True, False, False, False, False))
        assert install_pct(item, ItemKind.FRAME) == 38


class TestPolishSubtasks:
    def test_weights_match_documented_split(self):
        assert [(t.field, t.weight) for t in POLISH_SUBTASKS] == [
            ("polish_filler_coat", 20),
            ("polish_second_coat", 20),
            ("polish_final_coat", 40),
        ]

    def test_phase1_weights_sum_to_80(self):
        assert sum(t.weight for t in POLISH_SUBTASKS) == PHASE1_TOTAL


class TestPolishProgressPct:
    """Polish's own 80/10/10 schedule, sharing the door's checking_handover /
    balance_6m fields rather than a second parallel handover."""

    def _door(self, **overrides):
        base = {
            "polish_filler_coat": False,
            "polish_second_coat": False,
            "polish_final_coat": False,
            "checking_handover": False,
            "balance_6m": False,
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    def test_zero_when_nothing_done(self):
        assert polish_progress_pct(self._door()) == 0

    def test_each_coat_contributes_its_own_weight(self):
        assert polish_progress_pct(self._door(polish_filler_coat=True)) == 20
        assert polish_progress_pct(self._door(polish_second_coat=True)) == 20
        assert polish_progress_pct(self._door(polish_final_coat=True)) == 40

    def test_all_three_coats_reach_80(self):
        item = self._door(
            polish_filler_coat=True, polish_second_coat=True, polish_final_coat=True
        )
        assert polish_progress_pct(item) == 80

    def test_full_lifecycle_reaches_100(self):
        item = self._door(
            polish_filler_coat=True, polish_second_coat=True, polish_final_coat=True,
            checking_handover=True, balance_6m=True,
        )
        assert polish_progress_pct(item) == 100

    def test_shared_handover_field_still_counts_its_share_here(self):
        """The gate that stops checking_handover from being set before the
        coats are done lives in item_service, not in this pure function —
        polish_progress_pct just reads whatever the fields currently say."""
        assert polish_progress_pct(self._door(checking_handover=True)) == 10


class TestMortiseProgressPct:
    """No dedicated checklist: the existing lock_fitting step (DOOR_SUBTASKS'
    3rd phase-1 step) is the 80% earning event, then the shared handover and
    retention fields, matching the confirmed business rule."""

    def _door(self, **overrides):
        base = {"lock_fitting": False, "checking_handover": False, "balance_6m": False}
        base.update(overrides)
        return SimpleNamespace(**base)

    def test_zero_before_lock_fitting(self):
        assert mortise_progress_pct(self._door()) == 0

    def test_lock_fitting_alone_earns_80(self):
        assert mortise_progress_pct(self._door(lock_fitting=True)) == 80

    def test_full_lifecycle_reaches_100(self):
        item = self._door(lock_fitting=True, checking_handover=True, balance_6m=True)
        assert mortise_progress_pct(item) == 100

    def test_handover_without_lock_fitting_only_earns_its_own_share(self):
        assert mortise_progress_pct(self._door(checking_handover=True)) == 10


class TestPolishHandoverBlocked:
    def test_blocked_when_no_coats_done(self):
        assert polish_handover_blocked({}) is True

    def test_blocked_when_one_coat_still_missing(self):
        prospective = {
            "polish_filler_coat": True, "polish_second_coat": True, "polish_final_coat": False,
        }
        assert polish_handover_blocked(prospective) is True

    def test_not_blocked_once_all_three_are_true(self):
        prospective = {t.field: True for t in POLISH_SUBTASKS}
        assert polish_handover_blocked(prospective) is False


class TestIsMeasured:
    def test_door_needs_both_height_and_width(self):
        # Doors carry no wall_width attribute at all — that's what distinguishes
        # them from frames.
        assert is_measured(SimpleNamespace(height=None, width=None)) is False
        assert is_measured(SimpleNamespace(height=2100, width=None)) is False
        assert is_measured(SimpleNamespace(height=None, width=900)) is False
        assert is_measured(SimpleNamespace(height=2100, width=900)) is True

    def test_frame_needs_wall_width_and_frame_type_not_height_or_width(self):
        assert is_measured(
            SimpleNamespace(height=None, width=None, wall_width=None, frame_type="MB")
        ) is False
        assert is_measured(
            SimpleNamespace(height=None, width=None, wall_width=100, frame_type=None)
        ) is False
        assert is_measured(
            SimpleNamespace(height=None, width=None, wall_width=100, frame_type="MB")
        ) is True


class TestItemStage:
    """The five stages must be mutually exclusive and cover every combination
    item_stage can encounter."""

    def _row(self, *, phase, dispatched_on, status):
        return SimpleNamespace(phase=phase, dispatched_on=dispatched_on, status=status)

    def test_measurement_phase_is_measurement_stage_regardless_of_status(self):
        item = self._row(phase=Phase.MEASUREMENT.value, dispatched_on=None, status=None)
        assert item_stage(item) is ItemStage.MEASUREMENT

    def test_past_measurement_but_not_delivered_is_not_dispatched(self):
        item = self._row(phase=Phase.PRODUCTION.value, dispatched_on=None, status=None)
        assert item_stage(item) is ItemStage.NOT_DISPATCHED

    def test_delivered_with_no_progress_is_installation(self):
        item = self._row(
            phase=Phase.INSTALLATION.value, dispatched_on="2026-08-01",
            status=ItemStatus.DELIVERED,
        )
        assert item_stage(item) is ItemStage.INSTALLATION

    def test_in_progress_is_installation(self):
        item = self._row(
            phase=Phase.INSTALLATION.value, dispatched_on="2026-08-01",
            status=ItemStatus.IN_PROGRESS,
        )
        assert item_stage(item) is ItemStage.INSTALLATION

    def test_installed_is_handover(self):
        item = self._row(
            phase=Phase.INSTALLATION.value, dispatched_on="2026-08-01",
            status=ItemStatus.INSTALLED,
        )
        assert item_stage(item) is ItemStage.HANDOVER

    def test_checked_done_is_completed(self):
        item = self._row(
            phase=Phase.INSTALLATION.value, dispatched_on="2026-08-01",
            status=ItemStatus.CHECKED_DONE,
        )
        assert item_stage(item) is ItemStage.COMPLETED

    def test_status_past_pending_counts_as_delivered_even_without_a_dispatch_date(self):
        """Covers rows created before the dispatch flow existed."""
        item = self._row(phase=Phase.INSTALLATION.value, dispatched_on=None, status="In Progress")
        assert item_stage(item) is ItemStage.INSTALLATION

    @pytest.mark.parametrize("kind", list(ItemKind))
    def test_every_combination_yields_exactly_one_stage(self, kind):
        """Fuzzes phase/status/dispatched combinations to prove exclusivity: the
        function always returns exactly one of the five values, never raises."""
        phases = [p.value for p in Phase]
        statuses = [None, *[s.value for s in ItemStatus]]
        for phase in phases:
            for status in statuses:
                for dispatched in (None, "2026-08-01"):
                    item = self._row(phase=phase, dispatched_on=dispatched, status=status)
                    stage = item_stage(item)
                    assert stage in set(ItemStage)
