"""add item replacements

Revision ID: 0032
Revises: 0031
Create Date: 2026-08-13 20:00:00.000000

A door/frame owed a replacement — damaged, wrong size, or fitted at the wrong
opening. One append-only table, same shape as store_dispatch_returns: the
original item is never mutated, this just tracks the incident to a close.

Also adds `replacement_pending` (blocks handover while a replacement is open,
read by domain.installation.item_stage) and `added_on_site` (an opening site
staff added themselves, not from the imported building plan) to doors and
frames.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0032'
down_revision: Union[str, Sequence[str], None] = '0031'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'item_replacements',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('item_kind', sa.String(length=8), nullable=False),
        sa.Column('item_id', sa.Integer(), nullable=False),
        sa.Column('item_label', sa.String(length=120), nullable=True),
        sa.Column('reason', sa.String(length=32), nullable=False),
        sa.Column('qty', sa.Integer(), server_default='1', nullable=False),
        sa.Column('target_item_kind', sa.String(length=8), nullable=True),
        sa.Column('target_item_id', sa.Integer(), nullable=True),
        sa.Column('target_item_label', sa.String(length=120), nullable=True),
        sa.Column('photo_path', sa.String(length=500), nullable=True),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('state', sa.String(length=12), server_default='reported', nullable=False),
        sa.Column('fix', sa.String(length=12), nullable=True),
        sa.Column('cost_bearer', sa.String(length=12), nullable=True),
        sa.Column('reported_by_id', sa.Integer(), nullable=True),
        sa.Column('reported_by_label', sa.String(length=120), nullable=True),
        sa.Column('reviewed_by_id', sa.Integer(), nullable=True),
        sa.Column('reviewed_by_label', sa.String(length=120), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('review_note', sa.String(length=300), nullable=True),
        sa.Column('resent_on', sa.Date(), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['reported_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reviewed_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_item_replacements_id', 'item_replacements', ['id'])
    op.create_index('ix_item_replacements_project_id', 'item_replacements', ['project_id'])
    op.create_index('ix_item_replacements_item_id', 'item_replacements', ['item_id'])
    op.create_index('ix_item_replacements_created_at', 'item_replacements', ['created_at'])

    with op.batch_alter_table('doors', schema=None) as batch_op:
        batch_op.add_column(sa.Column('replacement_pending', sa.Boolean(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('added_on_site', sa.Boolean(), server_default='0', nullable=False))
    with op.batch_alter_table('frames', schema=None) as batch_op:
        batch_op.add_column(sa.Column('replacement_pending', sa.Boolean(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('added_on_site', sa.Boolean(), server_default='0', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('frames', schema=None) as batch_op:
        batch_op.drop_column('added_on_site')
        batch_op.drop_column('replacement_pending')
    with op.batch_alter_table('doors', schema=None) as batch_op:
        batch_op.drop_column('added_on_site')
        batch_op.drop_column('replacement_pending')

    op.drop_index('ix_item_replacements_created_at', table_name='item_replacements')
    op.drop_index('ix_item_replacements_item_id', table_name='item_replacements')
    op.drop_index('ix_item_replacements_project_id', table_name='item_replacements')
    op.drop_index('ix_item_replacements_id', table_name='item_replacements')
    op.drop_table('item_replacements')
