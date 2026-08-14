"""add item_events

Revision ID: 0012
Revises: 0011
Create Date: 2026-08-05 12:00:00.000000

Append-only history for doors and frames: a domain-event log (who did what,
when) rather than a raw field audit. project_id is denormalised so a project's
whole activity feed is a single indexed query.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0012'
down_revision: Union[str, Sequence[str], None] = '0011'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'item_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('item_kind', sa.String(length=8), nullable=False),
        sa.Column('item_id', sa.Integer(), nullable=False),
        sa.Column('item_label', sa.String(length=120), nullable=True),
        sa.Column('event_type', sa.String(length=24), nullable=False),
        sa.Column('detail', sa.String(length=300), nullable=True),
        sa.Column('actor_id', sa.Integer(), nullable=True),
        sa.Column('actor_label', sa.String(length=120), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('item_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_item_events_id'), ['id'], unique=False)
        batch_op.create_index(
            'ix_item_events_project_created', ['project_id', 'created_at'], unique=False
        )
        batch_op.create_index('ix_item_events_item', ['item_kind', 'item_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('item_events', schema=None) as batch_op:
        batch_op.drop_index('ix_item_events_item')
        batch_op.drop_index('ix_item_events_project_created')
        batch_op.drop_index(batch_op.f('ix_item_events_id'))
    op.drop_table('item_events')
