"""repair mislabelled door types and clear bogus delivery flags

Revision ID: 0004
Revises: 0002
Create Date: 2026-07-29

The prototype's building-plan importer used a column map that was wrong for 8 of
the 9 door types it read. Verified against the header row of
Legacy-Building-Report.xlsx (sheet "Door"):

    col   3    6    9   12   15   18   21   24   27   30
    real  MD   CT   GT   CB   MT   MB   CT1  MB1  GB   MT1
    used  MD   CB   MB1  MB2  MB3  CT   MT1  MT2  MT3  (never read)

Height and width were read at `col` and `col + 1`, so the dimensions are already
attached to the correct block -- only the label is wrong. This migration is
therefore a pure relabel: no row is created, deleted, or re-measured, and no
phase or installation progress is touched.

The old and new label sets overlap (CB, CT, MB1 and MT1 appear in both), so a
sequence of UPDATE statements would collide and corrupt the data. Both
directions run as a single atomic CASE expression.

Separately, the dispatch importer read a stride-2 sheet with a stride-3 map and
treated a neighbouring block's Height as a delivery flag, marking 12 arbitrary
doors as Delivered. Those flags are cleared here; re-upload the dispatch report
through the app to record deliveries correctly (that import is idempotent).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# prototype label -> true label
FORWARD = {
    "CB": "CT",
    "MB1": "GT",
    "MB2": "CB",
    "MB3": "MT",
    "CT": "MB",
    "MT1": "CT1",
    "MT2": "MB1",
    "MT3": "GB",
    # "MD" is already correct and is intentionally absent.
}
BACKWARD = {v: k for k, v in FORWARD.items()}

# Codes that only the broken importer could have produced. Their presence is how
# we detect that a database still needs repairing.
IMPOSSIBLE_CODES = ("MB2", "MB3", "MT2", "MT3")


def _remap(mapping: dict[str, str]) -> str:
    whens = " ".join(f"WHEN '{old}' THEN '{new}'" for old, new in mapping.items())
    return f"UPDATE doors SET door_type = CASE door_type {whens} ELSE door_type END"


def upgrade() -> None:
    bind = op.get_bind()

    before = bind.execute(sa.text("SELECT COUNT(*) FROM doors")).scalar()

    needs_repair = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM doors WHERE door_type IN "
            f"({', '.join(repr(c) for c in IMPOSSIBLE_CODES)})"
        )
    ).scalar()

    if not needs_repair:
        # A database built by the corrected importer has nothing to fix.
        return

    op.execute(sa.text(_remap(FORWARD)))

    # Delivery flags produced by the broken dispatch parser.
    op.execute(
        sa.text(
            "UPDATE doors SET status = 'Pending' "
            "WHERE status = 'Delivered' AND phase = 'Measurement'"
        )
    )

    after = bind.execute(sa.text("SELECT COUNT(*) FROM doors")).scalar()
    if before != after:
        raise RuntimeError(f"Door count changed during a relabel: {before} -> {after}")

    leftover = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM doors WHERE door_type IN "
            f"({', '.join(repr(c) for c in IMPOSSIBLE_CODES)})"
        )
    ).scalar()
    if leftover:
        raise RuntimeError(f"{leftover} door(s) still carry an impossible type code")


def downgrade() -> None:
    """Restore the prototype's labels.

    The cleared delivery flags are not restored: they were derived from
    misread cells and carried no real information.
    """
    op.execute(sa.text(_remap(BACKWARD)))
