"""rework specifications: free-form door/frame lists

Revision ID: 0028
Revises: 0027
Create Date: 2026-08-12 15:30:00.000000

project_door_specs moves from a fixed 3-category ('main'/'bed'/'bath') table
to a freely add-able list keyed by a user-chosen label — 'category' becomes
'label', existing rows are backfilled with the equivalent display name.
project_specifications (a project-level singleton, also carrying the paper
form's GST/prepared-by/checked-by/approved-by header fields) is replaced by
project_frame_specs, a freely add-able list like doors; the header sign-off
fields are dropped entirely (no longer part of the product). Any existing
singleton row is carried over as one frame spec labeled 'Frame'.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0028'
down_revision: Union[str, Sequence[str], None] = '0027'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CATEGORY_LABEL = {"main": "Main Door", "bed": "Bed Door", "bath": "Bath Door"}


def upgrade() -> None:
    bind = op.get_bind()

    with op.batch_alter_table('project_door_specs') as batch_op:
        batch_op.add_column(sa.Column('label', sa.String(length=60), nullable=True))
    for category, label in _CATEGORY_LABEL.items():
        bind.execute(
            sa.text("UPDATE project_door_specs SET label = :label WHERE category = :category"),
            {"label": label, "category": category},
        )
    # Any category outside the old fixed set (shouldn't exist, but be safe).
    bind.execute(
        sa.text("UPDATE project_door_specs SET label = category WHERE label IS NULL")
    )
    with op.batch_alter_table('project_door_specs') as batch_op:
        batch_op.drop_constraint('uq_project_door_spec', type_='unique')
        batch_op.alter_column('label', existing_type=sa.String(length=60), nullable=False)
        batch_op.drop_column('category')

    op.create_table(
        'project_frame_specs',
        sa.Column('id', sa.Integer(), primary_key=True, index=True),
        sa.Column(
            'project_id', sa.Integer(),
            sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False, index=True,
        ),
        sa.Column('label', sa.String(length=60), nullable=False),
        sa.Column('frame_type', sa.String(length=64), nullable=True),
        sa.Column('frame_style', sa.String(length=16), nullable=True),
        sa.Column('wall_thickness', sa.String(length=64), nullable=True),
        sa.Column('frame_thickness', sa.String(length=64), nullable=True),
        sa.Column('laminate_selection', sa.String(length=200), nullable=True),
        sa.Column('dati_check', sa.String(length=64), nullable=True),
        sa.Column('cover_molding', sa.String(length=120), nullable=True),
        sa.Column('rubber_seal_gasket', sa.String(length=32), nullable=True),
        sa.Column('jamb_1_mm', sa.Float(), nullable=True),
        sa.Column('jamb_2_mm', sa.Float(), nullable=True),
        sa.Column('freight_by', sa.String(length=16), nullable=True),
        sa.Column('additional_specifications', sa.String(length=2000), nullable=True),
    )
    bind.execute(sa.text(
        """
        INSERT INTO project_frame_specs (
            project_id, label, frame_type, frame_style, wall_thickness, frame_thickness,
            laminate_selection, dati_check, cover_molding, rubber_seal_gasket,
            jamb_1_mm, jamb_2_mm, freight_by, additional_specifications
        )
        SELECT
            project_id, 'Frame', frame_type, frame_style, wall_thickness, frame_thickness,
            laminate_selection, dati_check, cover_molding, rubber_seal_gasket,
            jamb_1_mm, jamb_2_mm, freight_by, additional_specifications
        FROM project_specifications
        """
    ))
    op.drop_table('project_specifications')


def downgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        'project_specifications',
        sa.Column(
            'project_id', sa.Integer(),
            sa.ForeignKey('projects.id', ondelete='CASCADE'), primary_key=True,
        ),
        sa.Column('frame_type', sa.String(length=64), nullable=True),
        sa.Column('frame_style', sa.String(length=16), nullable=True),
        sa.Column('wall_thickness', sa.String(length=64), nullable=True),
        sa.Column('frame_thickness', sa.String(length=64), nullable=True),
        sa.Column('laminate_selection', sa.String(length=200), nullable=True),
        sa.Column('dati_check', sa.String(length=64), nullable=True),
        sa.Column('cover_molding', sa.String(length=120), nullable=True),
        sa.Column('rubber_seal_gasket', sa.String(length=32), nullable=True),
        sa.Column('gst_no', sa.String(length=32), nullable=True),
        sa.Column('jamb_1_mm', sa.Float(), nullable=True),
        sa.Column('jamb_2_mm', sa.Float(), nullable=True),
        sa.Column('freight_by', sa.String(length=16), nullable=True),
        sa.Column('prepared_by', sa.String(length=120), nullable=True),
        sa.Column('checked_by', sa.String(length=120), nullable=True),
        sa.Column('approved_by', sa.String(length=120), nullable=True),
        sa.Column('additional_specifications', sa.String(length=2000), nullable=True),
    )
    bind.execute(sa.text(
        """
        INSERT INTO project_specifications (
            project_id, frame_type, frame_style, wall_thickness, frame_thickness,
            laminate_selection, dati_check, cover_molding, rubber_seal_gasket,
            jamb_1_mm, jamb_2_mm, freight_by, additional_specifications
        )
        SELECT
            project_id, frame_type, frame_style, wall_thickness, frame_thickness,
            laminate_selection, dati_check, cover_molding, rubber_seal_gasket,
            jamb_1_mm, jamb_2_mm, freight_by, additional_specifications
        FROM project_frame_specs
        WHERE id IN (SELECT MIN(id) FROM project_frame_specs GROUP BY project_id)
        """
    ))
    op.drop_table('project_frame_specs')

    with op.batch_alter_table('project_door_specs') as batch_op:
        batch_op.add_column(sa.Column('category', sa.String(length=16), nullable=True))
    bind.execute(sa.text("UPDATE project_door_specs SET category = 'main'"))
    with op.batch_alter_table('project_door_specs') as batch_op:
        batch_op.alter_column('category', existing_type=sa.String(length=16), nullable=False)
        batch_op.create_unique_constraint(
            'uq_project_door_spec', ['project_id', 'category']
        )
        batch_op.drop_column('label')
