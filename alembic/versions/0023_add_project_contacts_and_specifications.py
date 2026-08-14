"""add project contacts and specifications

Revision ID: 0023
Revises: 0022
Create Date: 2026-08-11 20:00:00.000000

Digitizes the paper door/frame order-spec forms: project_contacts (multiple
name+phone contacts per project, shown on the project view's location card),
project_door_specs (one row per fixed door category — main/bed/bath — for
wood/grade/lipping/design/laminate/qty/rate/door-type), and
project_specifications (single row per project for the frame spec plus the
order form's header fields — GST, jamb sizes, freight, sign-off names,
notes). Also adds the can_manage_specifications grant so an admin can hand
the specification tool to a site-staff member, same as every other
per-project tool.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0023'
down_revision: Union[str, Sequence[str], None] = '0022'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'project_contacts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('phone', sa.String(length=32), nullable=False),
        sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_project_contacts_id', 'project_contacts', ['id'])
    op.create_index('ix_project_contacts_project_id', 'project_contacts', ['project_id'])

    op.create_table(
        'project_door_specs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('category', sa.String(length=16), nullable=False),
        sa.Column('thickness', sa.String(length=64), nullable=True),
        sa.Column('wood', sa.String(length=64), nullable=True),
        sa.Column('grade', sa.String(length=32), nullable=True),
        sa.Column('lipping', sa.String(length=8), nullable=True),
        sa.Column('door_design', sa.String(length=32), nullable=True),
        sa.Column('design_front', sa.String(length=120), nullable=True),
        sa.Column('design_back', sa.String(length=120), nullable=True),
        sa.Column('total_qty', sa.Integer(), nullable=True),
        sa.Column('laminate_no_company', sa.String(length=200), nullable=True),
        sa.Column('rate_paise', sa.Integer(), nullable=True),
        sa.Column('door_type', sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'category', name='uq_project_door_spec'),
    )
    op.create_index('ix_project_door_specs_id', 'project_door_specs', ['id'])
    op.create_index('ix_project_door_specs_project_id', 'project_door_specs', ['project_id'])

    op.create_table(
        'project_specifications',
        sa.Column('project_id', sa.Integer(), nullable=False),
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
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('project_id'),
    )

    op.add_column(
        'project_staff_access',
        sa.Column('can_manage_specifications', sa.Boolean(), server_default='0', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('project_staff_access', 'can_manage_specifications')
    op.drop_table('project_specifications')
    op.drop_index('ix_project_door_specs_project_id', table_name='project_door_specs')
    op.drop_index('ix_project_door_specs_id', table_name='project_door_specs')
    op.drop_table('project_door_specs')
    op.drop_index('ix_project_contacts_project_id', table_name='project_contacts')
    op.drop_index('ix_project_contacts_id', table_name='project_contacts')
    op.drop_table('project_contacts')
