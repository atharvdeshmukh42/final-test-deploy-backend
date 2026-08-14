"""split pending reasons into builder and carpenter flags

Revision ID: 0013
Revises: 0012
Create Date: 2026-08-09 12:00:00.000000

The single "Flag an issue" reason on a door/frame conflated two unrelated
concerns: why a measurement/installation step is blocked (builder), and
carpentry defects found on the frame/door itself (carpenter). Splitting the
column lets both be flagged on the same item at once, independently cleared,
and reported on separately.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0013'
down_revision: Union[str, Sequence[str], None] = '0012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ('doors', 'frames'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column('pending_reasons', new_column_name='pending_reasons_builder')
            batch_op.alter_column('pending_timestamp', new_column_name='pending_timestamp_builder')
            batch_op.add_column(sa.Column('pending_reasons_carpenter', sa.String(), nullable=True))
            batch_op.add_column(
                sa.Column('pending_timestamp_carpenter', sa.DateTime(timezone=True), nullable=True)
            )


def downgrade() -> None:
    for table in ('doors', 'frames'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column('pending_timestamp_carpenter')
            batch_op.drop_column('pending_reasons_carpenter')
            batch_op.alter_column('pending_timestamp_builder', new_column_name='pending_timestamp')
            batch_op.alter_column('pending_reasons_builder', new_column_name='pending_reasons')
