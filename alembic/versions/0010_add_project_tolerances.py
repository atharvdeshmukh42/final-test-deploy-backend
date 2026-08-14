"""add project_tolerances

Revision ID: 0010
Revises: 0009
Create Date: 2026-08-04 01:00:00.000000

Per-project, per-door-type standard tolerance (mm), deducted from the raw
height/width when a door is measured. Mirrors project_rates.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0010'
down_revision: Union[str, Sequence[str], None] = '0009'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'project_tolerances',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('door_type', sa.String(length=32), nullable=False),
        sa.Column('height_tolerance', sa.Float(), nullable=True),
        sa.Column('width_tolerance', sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'door_type', name='uq_project_tolerance'),
    )
    with op.batch_alter_table('project_tolerances', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_project_tolerances_id'), ['id'], unique=False)
        batch_op.create_index(
            batch_op.f('ix_project_tolerances_project_id'), ['project_id'], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table('project_tolerances', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_project_tolerances_project_id'))
        batch_op.drop_index(batch_op.f('ix_project_tolerances_id'))
    op.drop_table('project_tolerances')
