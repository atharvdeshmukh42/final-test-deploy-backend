"""add contractor_payments

Revision ID: 0011
Revises: 0010
Create Date: 2026-08-04 02:00:00.000000

Per-project, partial contractor payments. The outstanding balance for a project
is its earned payout minus the sum of its payments; the rows form the history.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0011'
down_revision: Union[str, Sequence[str], None] = '0010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'contractor_payments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('contractor_id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('amount_paise', sa.Integer(), nullable=False),
        sa.Column('paid_on', sa.Date(), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['contractor_id'], ['contractors.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('contractor_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_contractor_payments_id'), ['id'], unique=False)
        batch_op.create_index(
            batch_op.f('ix_contractor_payments_contractor_id'), ['contractor_id'], unique=False
        )
        batch_op.create_index(
            batch_op.f('ix_contractor_payments_project_id'), ['project_id'], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table('contractor_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_contractor_payments_project_id'))
        batch_op.drop_index(batch_op.f('ix_contractor_payments_contractor_id'))
        batch_op.drop_index(batch_op.f('ix_contractor_payments_id'))
    op.drop_table('contractor_payments')
