"""add project contact info and rate-card default prices

Revision ID: 0014
Revises: 0013
Create Date: 2026-08-09 13:00:00.000000

Site contact info (location/address/phone/map link) shown on the project view
and used to filter the projects list. The two default-price columns pre-fill a
door type's polish/mortise price the first time it's turned on in the rate
card; they do not themselves affect payout.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0014'
down_revision: Union[str, Sequence[str], None] = '0013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('location', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('address', sa.String(length=1000), nullable=True))
        batch_op.add_column(sa.Column('phone', sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column('map_link', sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column('default_polish_price_paise', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('default_mortise_price_paise', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_projects_location'), ['location'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_projects_location'))
        batch_op.drop_column('default_mortise_price_paise')
        batch_op.drop_column('default_polish_price_paise')
        batch_op.drop_column('map_link')
        batch_op.drop_column('phone')
        batch_op.drop_column('address')
        batch_op.drop_column('location')
