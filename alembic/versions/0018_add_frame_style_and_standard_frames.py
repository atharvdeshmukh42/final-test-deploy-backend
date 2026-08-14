"""add frame_style and project_standard_frames

Revision ID: 0018
Revises: 0017
Create Date: 2026-08-09 15:00:00.000000

Frame classification (Standard / Wall to Wall / Half), distinct from the
existing frame_type room code. project_standard_frames is the per-project,
per-frame-type standard wall width (mm), consulted only when a frame's
frame_style is 'standard'. Mirrors project_tolerances.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0018'
down_revision: Union[str, Sequence[str], None] = '0017'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('frames', schema=None) as batch_op:
        batch_op.add_column(sa.Column('frame_style', sa.String(length=16), nullable=True))

    op.create_table(
        'project_standard_frames',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('frame_type', sa.String(length=32), nullable=False),
        sa.Column('is_enabled', sa.Boolean(), nullable=False),
        sa.Column('wall_width', sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'frame_type', name='uq_project_standard_frame'),
    )
    with op.batch_alter_table('project_standard_frames', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_project_standard_frames_id'), ['id'], unique=False
        )
        batch_op.create_index(
            batch_op.f('ix_project_standard_frames_project_id'), ['project_id'], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table('project_standard_frames', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_project_standard_frames_project_id'))
        batch_op.drop_index(batch_op.f('ix_project_standard_frames_id'))
    op.drop_table('project_standard_frames')

    with op.batch_alter_table('frames', schema=None) as batch_op:
        batch_op.drop_column('frame_style')
