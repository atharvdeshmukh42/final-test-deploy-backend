"""add polish coat checklist and opening side to doors

Revision ID: 0017
Revises: 0016
Create Date: 2026-08-09 13:45:00.000000

Three door-only polish checklist steps (filler/second/final coat), tracked
only when the door's rate-card type has polish enabled, plus which side the
door opens (left/right), captured at measurement time.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0017'
down_revision: Union[str, Sequence[str], None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('doors', schema=None) as batch_op:
        batch_op.add_column(sa.Column('opening_side', sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column('polish_filler_coat', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('polish_second_coat', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('polish_final_coat', sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('doors', schema=None) as batch_op:
        batch_op.drop_column('polish_final_coat')
        batch_op.drop_column('polish_second_coat')
        batch_op.drop_column('polish_filler_coat')
        batch_op.drop_column('opening_side')
