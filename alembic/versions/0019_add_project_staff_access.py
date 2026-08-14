"""add project_staff_access

Revision ID: 0019
Revises: 0018
Create Date: 2026-08-10 12:00:00.000000

Per-project, per-site-staff-member tool grants (admin picks which of the
project's tools — edit, rates, tolerances, mortise locks, payment, activity,
reports, send-to-production — each assigned site-staff member can use).
Admin/supervisor are unaffected: they keep full access by role and never get
a row here. Backfills one row per existing project_staff assignment with
can_send_to_production already on, so every currently-assigned site-staff
member can send measurements to production immediately, matching every other
flag's locked-down default.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0019'
down_revision: Union[str, Sequence[str], None] = '0018'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'project_staff_access',
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('can_edit_project', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('can_manage_rates', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('can_manage_tolerances', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('can_manage_mortise_locks', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('can_view_payment', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('can_view_activity', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('can_view_reports', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('can_send_to_production', sa.Boolean(), nullable=False, server_default='1'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('project_id', 'user_id'),
    )

    op.execute(
        """
        INSERT INTO project_staff_access (project_id, user_id, can_send_to_production)
        SELECT ps.project_id, ps.user_id, 1
        FROM project_staff ps
        JOIN users u ON u.id = ps.user_id
        WHERE u.role = 'site_staff'
        """
    )


def downgrade() -> None:
    op.drop_table('project_staff_access')
