"""add polish and mortise lock columns to project_rates

Revision ID: 0016
Revises: 0015
Create Date: 2026-08-09 13:30:00.000000

Door-only rate-card add-ons: whether a door type has polish and/or a mortise
lock, and their prices in paise. Never meaningful for frame rows; enforced at
the service layer, not by a DB constraint (mirrors how other kind-specific
fields are handled elsewhere in this schema).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0016'
down_revision: Union[str, Sequence[str], None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('project_rates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('has_polish', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('polish_price_paise', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('mortise_lock_type_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('mortise_price_paise', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            'fk_project_rates_mortise_lock_type_id',
            'mortise_lock_types',
            ['mortise_lock_type_id'],
            ['id'],
            ondelete='SET NULL',
        )
        batch_op.create_index(
            batch_op.f('ix_project_rates_mortise_lock_type_id'),
            ['mortise_lock_type_id'],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table('project_rates', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_project_rates_mortise_lock_type_id'))
        batch_op.drop_constraint('fk_project_rates_mortise_lock_type_id', type_='foreignkey')
        batch_op.drop_column('mortise_price_paise')
        batch_op.drop_column('mortise_lock_type_id')
        batch_op.drop_column('polish_price_paise')
        batch_op.drop_column('has_polish')
