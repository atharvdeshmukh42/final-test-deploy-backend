"""add mortise_lock_types

Revision ID: 0015
Revises: 0014
Create Date: 2026-08-09 13:15:00.000000

Per-project catalog of mortise lock types, each with its own measurements
(height from bottom, width from side, lock height/thickness/width/inner
thickness). Mirrors project_tolerances/project_rates.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0015'
down_revision: Union[str, Sequence[str], None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'mortise_lock_types',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('height_from_bottom', sa.Float(), nullable=False),
        sa.Column('width_from_side', sa.Float(), nullable=False),
        sa.Column('lock_height', sa.Float(), nullable=False),
        sa.Column('lock_thickness', sa.Float(), nullable=False),
        sa.Column('lock_width', sa.Float(), nullable=False),
        sa.Column('lock_inner_thickness', sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'name', name='uq_mortise_lock_type_name'),
    )
    with op.batch_alter_table('mortise_lock_types', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_mortise_lock_types_id'), ['id'], unique=False)
        batch_op.create_index(
            batch_op.f('ix_mortise_lock_types_project_id'), ['project_id'], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table('mortise_lock_types', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_mortise_lock_types_project_id'))
        batch_op.drop_index(batch_op.f('ix_mortise_lock_types_id'))
    op.drop_table('mortise_lock_types')
