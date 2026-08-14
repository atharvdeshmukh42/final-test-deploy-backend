"""add role access defaults

Revision ID: 0031
Revises: 0030
Create Date: 2026-08-13 12:00:00.000000

Portfolio-wide default access per role, admin-editable from the global
Access page — what a ProjectStaffAccess row falls back to when nothing's
overridden for a given project. One row per non-admin role, seeded here with
exactly the values that were previously hardcoded in access_service.py, so
nothing changes for anyone until an admin actively edits a default.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0031'
down_revision: Union[str, Sequence[str], None] = '0030'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LEVEL_TOOLS = (
    'project_level', 'rates_level', 'tolerances_level', 'mortise_locks_level',
    'store_level', 'specifications_level', 'payment_level',
)

_SEED = {
    'supervisor': {t: 'edit' for t in _LEVEL_TOOLS},
    'store': {**{t: 'none' for t in _LEVEL_TOOLS}, 'store_level': 'edit'},
    'accounts': {**{t: 'none' for t in _LEVEL_TOOLS}, 'payment_level': 'edit'},
    'site_staff': {t: 'none' for t in _LEVEL_TOOLS},
}
_SEED_FLAGS = {
    'supervisor': {'can_view_activity': True, 'can_view_reports': True, 'can_send_to_production': True},
    'store': {'can_view_activity': True, 'can_view_reports': True, 'can_send_to_production': True},
    'accounts': {'can_view_activity': True, 'can_view_reports': True, 'can_send_to_production': True},
    # send_to_production flips to True per-project via the explicit row
    # project_service.set_staff creates on assignment, not by role default.
    'site_staff': {'can_view_activity': False, 'can_view_reports': False, 'can_send_to_production': False},
}


def upgrade() -> None:
    op.create_table(
        'role_access_defaults',
        sa.Column('role', sa.String(length=16), primary_key=True),
        sa.Column('project_level', sa.String(length=4), nullable=False),
        sa.Column('rates_level', sa.String(length=4), nullable=False),
        sa.Column('tolerances_level', sa.String(length=4), nullable=False),
        sa.Column('mortise_locks_level', sa.String(length=4), nullable=False),
        sa.Column('store_level', sa.String(length=4), nullable=False),
        sa.Column('specifications_level', sa.String(length=4), nullable=False),
        sa.Column('payment_level', sa.String(length=4), nullable=False),
        sa.Column('can_view_activity', sa.Boolean(), nullable=False),
        sa.Column('can_view_reports', sa.Boolean(), nullable=False),
        sa.Column('can_send_to_production', sa.Boolean(), nullable=False),
    )
    table = sa.table(
        'role_access_defaults',
        sa.column('role', sa.String),
        *[sa.column(t, sa.String) for t in _LEVEL_TOOLS],
        sa.column('can_view_activity', sa.Boolean),
        sa.column('can_view_reports', sa.Boolean),
        sa.column('can_send_to_production', sa.Boolean),
    )
    op.bulk_insert(table, [
        {'role': role, **_SEED[role], **_SEED_FLAGS[role]}
        for role in ('supervisor', 'store', 'accounts', 'site_staff')
    ])


def downgrade() -> None:
    op.drop_table('role_access_defaults')
