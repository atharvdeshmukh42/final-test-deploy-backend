"""add material requests

Revision ID: 0025
Revises: 0024
Create Date: 2026-08-12 11:00:00.000000

A site-staff member's material request (a cart of items/quantities), with
the same request/review shape as project_expenses and contractor_payments.
Accepting a request creates a store_dispatch (linked via dispatch_id) with
the requested lines; rejecting leaves no dispatch. Also gives
store_dispatches a real actor reference (dispatched_by_id) alongside the
existing name-snapshot column, for a proper audit trail.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0025'
down_revision: Union[str, Sequence[str], None] = '0024'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('store_dispatches') as batch_op:
        batch_op.add_column(sa.Column('dispatched_by_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            'fk_store_dispatches_dispatched_by_id', 'users', ['dispatched_by_id'], ['id'],
            ondelete='SET NULL',
        )

    op.create_table(
        'store_requests',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('status', sa.String(length=12), server_default='pending', nullable=False),
        sa.Column('requested_by_id', sa.Integer(), nullable=True),
        sa.Column('requested_by_label', sa.String(length=120), nullable=True),
        sa.Column('reviewed_by_id', sa.Integer(), nullable=True),
        sa.Column('reviewed_by_label', sa.String(length=120), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('review_note', sa.String(length=500), nullable=True),
        sa.Column('dispatch_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['requested_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reviewed_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['dispatch_id'], ['store_dispatches.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_store_requests_id', 'store_requests', ['id'])
    op.create_index('ix_store_requests_project_id', 'store_requests', ['project_id'])
    op.create_index('ix_store_requests_created_at', 'store_requests', ['created_at'])

    op.create_table(
        'store_request_lines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('request_id', sa.Integer(), nullable=False),
        sa.Column('store_item_id', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('item_name', sa.String(length=200), nullable=False),
        sa.Column('item_kind', sa.String(length=12), nullable=False),
        sa.ForeignKeyConstraint(['request_id'], ['store_requests.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['store_item_id'], ['store_items.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_store_request_lines_id', 'store_request_lines', ['id'])
    op.create_index('ix_store_request_lines_request_id', 'store_request_lines', ['request_id'])
    op.create_index(
        'ix_store_request_lines_store_item_id', 'store_request_lines', ['store_item_id']
    )


def downgrade() -> None:
    op.drop_table('store_request_lines')
    op.drop_table('store_requests')

    with op.batch_alter_table('store_dispatches') as batch_op:
        batch_op.drop_constraint('fk_store_dispatches_dispatched_by_id', type_='foreignkey')
        batch_op.drop_column('dispatched_by_id')
