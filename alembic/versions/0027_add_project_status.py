"""add project status

Revision ID: 0027
Revises: 0026
Create Date: 2026-08-12 15:00:00.000000

Adds projects.status ('active' | 'completed'), defaulting every existing and
future row to 'active' so nothing changes visibility until an admin or
supervisor explicitly marks a project complete.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0027'
down_revision: Union[str, Sequence[str], None] = '0026'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('projects') as batch_op:
        batch_op.add_column(
            sa.Column('status', sa.String(length=16), server_default='active', nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table('projects') as batch_op:
        batch_op.drop_column('status')
