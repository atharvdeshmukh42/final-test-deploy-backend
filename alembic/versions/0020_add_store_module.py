"""add store module

Revision ID: 0020
Revises: 0019
Create Date: 2026-08-11 12:00:00.000000

The Store module: a company-wide material/consumable catalog (store_items),
per-project dispatch batches (store_dispatches / store_dispatch_lines), and a
per-project bill-of-materials for how much one door/frame type of a given
type consumes (store_utilization_lines) — used to estimate remaining stock.
Also adds the can_manage_store grant to project_staff_access so an admin can
let a site-staff member dispatch material and edit utilization on a project.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0020'
down_revision: Union[str, Sequence[str], None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'store_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('specification', sa.String(length=300), nullable=True),
        sa.Column('brand', sa.String(length=120), nullable=True),
        sa.Column('kind', sa.String(length=12), nullable=False),
        sa.Column('image_path', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_store_items_id', 'store_items', ['id'])
    op.create_index('ix_store_items_name', 'store_items', ['name'])

    op.create_table(
        'store_dispatches',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('dispatched_by', sa.String(length=200), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_store_dispatches_id', 'store_dispatches', ['id'])
    op.create_index('ix_store_dispatches_project_id', 'store_dispatches', ['project_id'])
    op.create_index('ix_store_dispatches_created_at', 'store_dispatches', ['created_at'])

    op.create_table(
        'store_dispatch_lines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('dispatch_id', sa.Integer(), nullable=False),
        sa.Column('store_item_id', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('item_name', sa.String(length=200), nullable=False),
        sa.Column('item_kind', sa.String(length=12), nullable=False),
        sa.ForeignKeyConstraint(['dispatch_id'], ['store_dispatches.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['store_item_id'], ['store_items.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_store_dispatch_lines_id', 'store_dispatch_lines', ['id'])
    op.create_index('ix_store_dispatch_lines_dispatch_id', 'store_dispatch_lines', ['dispatch_id'])
    op.create_index('ix_store_dispatch_lines_store_item_id', 'store_dispatch_lines', ['store_item_id'])

    op.create_table(
        'store_utilization_lines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('item_kind', sa.String(length=8), nullable=False),
        sa.Column('type_code', sa.String(length=32), nullable=False),
        sa.Column('store_item_id', sa.Integer(), nullable=False),
        sa.Column('qty_per_unit', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['store_item_id'], ['store_items.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'item_kind', 'type_code', 'store_item_id', name='uq_store_utilization_line'),
    )
    op.create_index('ix_store_utilization_lines_id', 'store_utilization_lines', ['id'])
    op.create_index('ix_store_utilization_lines_project_id', 'store_utilization_lines', ['project_id'])
    op.create_index('ix_store_utilization_lines_store_item_id', 'store_utilization_lines', ['store_item_id'])

    op.add_column(
        'project_staff_access',
        sa.Column('can_manage_store', sa.Boolean(), nullable=False, server_default='0'),
    )


def downgrade() -> None:
    op.drop_column('project_staff_access', 'can_manage_store')
    op.drop_table('store_utilization_lines')
    op.drop_table('store_dispatch_lines')
    op.drop_table('store_dispatches')
    op.drop_table('store_items')
