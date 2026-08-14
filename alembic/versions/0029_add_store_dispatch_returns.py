"""add store dispatch returns

Revision ID: 0029
Revises: 0028
Create Date: 2026-08-13 09:00:00.000000

A quantity-aware "material brought back" record against a dispatch line —
never mutates or deletes the original line, just adds an offsetting entry so
stock estimates and the transaction feed both reflect the return.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0029'
down_revision: Union[str, Sequence[str], None] = '0028'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'store_dispatch_returns',
        sa.Column('id', sa.Integer(), primary_key=True, index=True),
        sa.Column(
            'dispatch_line_id', sa.Integer(),
            sa.ForeignKey('store_dispatch_lines.id', ondelete='CASCADE'),
            nullable=False, index=True,
        ),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column(
            'returned_by_id', sa.Integer(),
            sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True,
        ),
        sa.Column('returned_by_label', sa.String(length=200), nullable=True),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), nullable=False,
            server_default=sa.func.now(), index=True,
        ),
    )


def downgrade() -> None:
    op.drop_table('store_dispatch_returns')
