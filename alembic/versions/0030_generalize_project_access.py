"""generalize project access to tri-state levels, every role

Revision ID: 0030
Revises: 0029
Create Date: 2026-08-13 10:00:00.000000

project_staff_access moves from 10 booleans (meaningful only for site-staff,
since only site-staff ever got a row) to 7 tri-state 'none'/'view'/'edit'
level columns plus 3 flags — and, more importantly, every column becomes
NULLable with NO default. NULL now means "not overridden here, use the
caller's role default" (see access_service.ROLE_LEVEL_DEFAULTS /
ROLE_FLAG_DEFAULTS); it must never be confused with an explicit
AccessLevel.NONE / False, which is a real admin-chosen restriction. A shared
column default can't represent "differs by role" (supervisor's default is
Edit, site-staff's is None), so unlike before, an unset field can no longer
default to a fixed value at the DB level.

Existing rows are all site-staff (the only role that ever got one before
this migration), so backfilling their True flags into the matching level and
leaving everything else NULL is exactly correct: site-staff's role default
is None everywhere except send_to_production, which already defaults True
and is left untouched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0030'
down_revision: Union[str, Sequence[str], None] = '0029'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LEVEL_FROM_BOOL = [
    ("project_level", "can_edit_project", "edit"),
    ("rates_level", "can_manage_rates", "edit"),
    ("tolerances_level", "can_manage_tolerances", "edit"),
    ("mortise_locks_level", "can_manage_mortise_locks", "edit"),
    ("store_level", "can_manage_store", "edit"),
    ("specifications_level", "can_manage_specifications", "edit"),
    ("payment_level", "can_view_payment", "view"),
]


def upgrade() -> None:
    bind = op.get_bind()

    with op.batch_alter_table('project_staff_access') as batch_op:
        for level_col, _bool_col, _level in _LEVEL_FROM_BOOL:
            batch_op.add_column(sa.Column(level_col, sa.String(length=4), nullable=True))

    for level_col, bool_col, level in _LEVEL_FROM_BOOL:
        bind.execute(sa.text(
            f"UPDATE project_staff_access SET {level_col} = :level WHERE {bool_col} = 1"  # noqa: S608
        ), {"level": level})

    with op.batch_alter_table('project_staff_access') as batch_op:
        for _level_col, bool_col, _level in _LEVEL_FROM_BOOL:
            batch_op.drop_column(bool_col)
        batch_op.alter_column(
            'can_view_activity', existing_type=sa.Boolean(), nullable=True, server_default=None
        )
        batch_op.alter_column(
            'can_view_reports', existing_type=sa.Boolean(), nullable=True, server_default=None
        )
        batch_op.alter_column(
            'can_send_to_production', existing_type=sa.Boolean(), nullable=True, server_default=None
        )


def downgrade() -> None:
    bind = op.get_bind()

    with op.batch_alter_table('project_staff_access') as batch_op:
        for _level_col, bool_col, _level in _LEVEL_FROM_BOOL:
            batch_op.add_column(
                sa.Column(bool_col, sa.Boolean(), server_default='0', nullable=False)
            )
        batch_op.alter_column(
            'can_view_activity', existing_type=sa.Boolean(), nullable=False, server_default='0'
        )
        batch_op.alter_column(
            'can_view_reports', existing_type=sa.Boolean(), nullable=False, server_default='0'
        )
        batch_op.alter_column(
            'can_send_to_production', existing_type=sa.Boolean(), nullable=False, server_default='1'
        )

    for level_col, bool_col, level in _LEVEL_FROM_BOOL:
        bind.execute(sa.text(
            f"UPDATE project_staff_access SET {bool_col} = 1 WHERE {level_col} = :level"  # noqa: S608
        ), {"level": level})

    with op.batch_alter_table('project_staff_access') as batch_op:
        for level_col, _bool_col, _level in _LEVEL_FROM_BOOL:
            batch_op.drop_column(level_col)
