"""add total cost and payment review

Revision ID: 0024
Revises: 0023
Create Date: 2026-08-12 10:00:00.000000

Two additions for the payment page:
- projects.total_cost_paise: the project's contract value, set manually
  (unrelated to the live-computed "earned" payout).
- contractor_payments gains the same request/review shape as
  project_expenses (status + requested_by/reviewed_by snapshots), so a
  site-staff member can submit a payment for a project and an
  admin/supervisor/accounts user can accept or reject it. Existing rows
  default to 'accepted' — they were all direct, already-settled records.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0024'
down_revision: Union[str, Sequence[str], None] = '0023'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('projects') as batch_op:
        batch_op.add_column(sa.Column('total_cost_paise', sa.Integer(), nullable=True))

    with op.batch_alter_table('contractor_payments') as batch_op:
        batch_op.add_column(
            sa.Column('status', sa.String(length=12), server_default='accepted', nullable=False)
        )
        batch_op.add_column(sa.Column('requested_by_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('requested_by_label', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('reviewed_by_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('reviewed_by_label', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('review_note', sa.String(length=500), nullable=True))
        batch_op.create_foreign_key(
            'fk_contractor_payments_requested_by_id', 'users', ['requested_by_id'], ['id'],
            ondelete='SET NULL',
        )
        batch_op.create_foreign_key(
            'fk_contractor_payments_reviewed_by_id', 'users', ['reviewed_by_id'], ['id'],
            ondelete='SET NULL',
        )


def downgrade() -> None:
    with op.batch_alter_table('contractor_payments') as batch_op:
        batch_op.drop_constraint('fk_contractor_payments_reviewed_by_id', type_='foreignkey')
        batch_op.drop_constraint('fk_contractor_payments_requested_by_id', type_='foreignkey')
        batch_op.drop_column('review_note')
        batch_op.drop_column('reviewed_at')
        batch_op.drop_column('reviewed_by_label')
        batch_op.drop_column('reviewed_by_id')
        batch_op.drop_column('requested_by_label')
        batch_op.drop_column('requested_by_id')
        batch_op.drop_column('status')

    with op.batch_alter_table('projects') as batch_op:
        batch_op.drop_column('total_cost_paise')
