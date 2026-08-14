"""remove phantom frame rows created by a case-sensitive skip check

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-30

The prototype's frame importer decided whether a flat has a given frame type by
comparing the Height cell against the literal string 'NO':

    if val != 'NO':   # creates a frame

Legacy-Frame-Report.xlsx spells that marker 'NO' on every row except flat 105's
GT column, which reads 'No'. The comparison is case-sensitive, so that one cell
fell through and a frame was created for a flat the report explicitly excludes.
The corrected importer normalises case, so it will not recreate the row.

Scope: this removes only rows that are provably phantom AND carry no work --
no measurement, no installation progress, no pending reason, and still sitting
at the initial Measurement/Pending state. A phantom row that somebody has since
measured or progressed is left alone and reported, because at that point it
holds real information that a migration should not silently discard.

The report calls for 96 GT frames; before this migration the database held 97.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (project name, flat number, frame type) pairs the source report excludes.
PHANTOMS = [("Kairos C Wing", "105", "GT")]

_UNTOUCHED = """
    height IS NULL AND width IS NULL AND wall_width IS NULL
    AND COALESCE(jam_1st, 0) = 0
    AND COALESCE(jam_2nd, 0) = 0
    AND COALESCE(gasket_machine, 0) = 0
    AND COALESCE(checking_handover, 0) = 0
    AND COALESCE(balance_6m, 0) = 0
    AND pending_reasons IS NULL
    AND COALESCE(phase, 'Measurement') = 'Measurement'
    AND COALESCE(status, 'Pending') = 'Pending'
"""

_LOCATE = sa.text(
    """
    SELECT fr.id FROM frames fr
      JOIN flats fl  ON fr.flat_id = fl.id
      JOIN floors fo ON fl.floor_id = fo.id
      JOIN projects p ON fo.project_id = p.id
    WHERE p.name = :project AND fl.flat_number = :flat AND fr.frame_type = :type
    """
)


def upgrade() -> None:
    bind = op.get_bind()

    for project, flat, frame_type in PHANTOMS:
        params = {"project": project, "flat": flat, "type": frame_type}
        ids = [row[0] for row in bind.execute(_LOCATE, params)]
        if not ids:
            continue  # already clean, or a database built by the fixed importer

        placeholders = ", ".join(str(int(i)) for i in ids)
        removable = [
            row[0]
            for row in bind.execute(
                sa.text(f"SELECT id FROM frames WHERE id IN ({placeholders}) AND {_UNTOUCHED}")
            )
        ]

        for frame_id in removable:
            bind.execute(sa.text("DELETE FROM frames WHERE id = :id"), {"id": frame_id})

        kept = set(ids) - set(removable)
        if kept:
            print(
                f"0005: kept frame id(s) {sorted(kept)} for flat {flat} {frame_type}: "
                "the row is absent from the source report but has recorded work. "
                "Review it by hand."
            )


def downgrade() -> None:
    """Not reversible.

    The deleted rows held no information beyond their own existence, and that
    existence was a parsing artefact. Recreating them would reintroduce the bug.
    """
