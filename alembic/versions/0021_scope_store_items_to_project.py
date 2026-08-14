"""scope store items to project

Revision ID: 0021
Revises: 0020
Create Date: 2026-08-11 15:00:00.000000

Makes the material/consumable catalog per-project instead of company-wide —
a shared list across every job was set to grow unwieldy. store_items had no
rows in production yet (the module shipped in the prior revision and hadn't
been used), so this adds project_id as NOT NULL directly rather than
backfilling.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0021'
down_revision: Union[str, Sequence[str], None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('store_items') as batch_op:
        batch_op.add_column(sa.Column('project_id', sa.Integer(), nullable=False))
        batch_op.create_index('ix_store_items_project_id', ['project_id'])
        batch_op.create_foreign_key(
            'fk_store_items_project_id', 'projects', ['project_id'], ['id'], ondelete='CASCADE'
        )


def downgrade() -> None:
    with op.batch_alter_table('store_items') as batch_op:
        batch_op.drop_constraint('fk_store_items_project_id', type_='foreignkey')
        batch_op.drop_index('ix_store_items_project_id')
        batch_op.drop_column('project_id')
