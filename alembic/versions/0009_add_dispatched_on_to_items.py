"""add dispatched_on to doors and frames

Revision ID: 0009
Revises: 0008
Create Date: 2026-08-04 00:30:00.000000

The dispatch import records the day each door/frame was dispatched/delivered to
site. The presence of this date unlocks installation for that item.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0009'
down_revision: Union[str, Sequence[str], None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('doors', schema=None) as batch_op:
        batch_op.add_column(sa.Column('dispatched_on', sa.Date(), nullable=True))
    with op.batch_alter_table('frames', schema=None) as batch_op:
        batch_op.add_column(sa.Column('dispatched_on', sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('frames', schema=None) as batch_op:
        batch_op.drop_column('dispatched_on')
    with op.batch_alter_table('doors', schema=None) as batch_op:
        batch_op.drop_column('dispatched_on')
