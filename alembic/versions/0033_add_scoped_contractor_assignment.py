"""add scoped contractor assignment

Revision ID: 0033
Revises: 0032
Create Date: 2026-08-14 10:00:00.000000

One project, several contractors — split by floor and by flat.

`floors.contractor_id` and `flats.contractor_id` are optional overrides of the
project's existing `contractor_id`, which keeps its meaning as the project-wide
default. Resolution is flat > floor > project, so nothing needs backfilling:
every existing project carries on with one contractor covering everything.

`project_rates.contractor_id` splits the rate card into a default (NULL) and
per-contractor overrides. Existing rows migrate to the default card untouched
by virtue of the column being added nullable.

`contractor_handovers` / `item_earning_credits` freeze what an outgoing
contractor had earned when work changes hands, so a reassignment can never
move their money onto their successor.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0033'
down_revision: Union[str, Sequence[str], None] = '0032'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('floors', schema=None) as batch_op:
        batch_op.add_column(sa.Column('contractor_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            'fk_floors_contractor_id', 'contractors', ['contractor_id'], ['id'],
            ondelete='SET NULL',
        )
        batch_op.create_index('ix_floors_contractor_id', ['contractor_id'])

    with op.batch_alter_table('flats', schema=None) as batch_op:
        batch_op.add_column(sa.Column('contractor_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            'fk_flats_contractor_id', 'contractors', ['contractor_id'], ['id'],
            ondelete='SET NULL',
        )
        batch_op.create_index('ix_flats_contractor_id', ['contractor_id'])

    # The unique key gains contractor_id so one type can be priced once per
    # contractor plus once for the default card.
    with op.batch_alter_table('project_rates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('contractor_id', sa.Integer(), nullable=True))
        # An override may price only the add-ons and inherit the base rate, so
        # the base has to be droppable. Widening only — no existing row is NULL.
        batch_op.alter_column('price_paise', existing_type=sa.Integer(), nullable=True)
        batch_op.drop_constraint('uq_project_rate', type_='unique')
        batch_op.create_unique_constraint(
            'uq_project_rate', ['project_id', 'contractor_id', 'item_kind', 'type_code']
        )
        batch_op.create_foreign_key(
            'fk_project_rates_contractor_id', 'contractors', ['contractor_id'], ['id'],
            ondelete='CASCADE',
        )
        batch_op.create_index('ix_project_rates_contractor_id', ['contractor_id'])

    op.create_table(
        'contractor_handovers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('from_contractor_id', sa.Integer(), nullable=False),
        sa.Column('to_contractor_id', sa.Integer(), nullable=True),
        sa.Column('scope', sa.String(length=8), nullable=False),
        sa.Column('floor_id', sa.Integer(), nullable=True),
        sa.Column('flat_id', sa.Integer(), nullable=True),
        sa.Column('scope_label', sa.String(length=120), nullable=True),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        sa.Column('created_by_label', sa.String(length=120), nullable=True),
        sa.Column('happened_at', sa.DateTime(timezone=True),
                  server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['from_contractor_id'], ['contractors.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['to_contractor_id'], ['contractors.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['floor_id'], ['floors.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['flat_id'], ['flats.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_contractor_handovers_id', 'contractor_handovers', ['id'])
    op.create_index('ix_contractor_handovers_project_id', 'contractor_handovers', ['project_id'])
    op.create_index(
        'ix_contractor_handovers_from_contractor_id', 'contractor_handovers',
        ['from_contractor_id'],
    )
    op.create_index(
        'ix_contractor_handovers_to_contractor_id', 'contractor_handovers', ['to_contractor_id']
    )
    op.create_index(
        'ix_contractor_handovers_happened_at', 'contractor_handovers', ['happened_at']
    )

    op.create_table(
        'item_earning_credits',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('handover_id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('contractor_id', sa.Integer(), nullable=False),
        sa.Column('item_kind', sa.String(length=8), nullable=False),
        sa.Column('item_id', sa.Integer(), nullable=False),
        sa.Column('item_label', sa.String(length=120), nullable=True),
        sa.Column('earned_paise', sa.Integer(), nullable=False),
        sa.Column('progress_pct', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ['handover_id'], ['contractor_handovers.id'], ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['contractor_id'], ['contractors.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_item_earning_credits_id', 'item_earning_credits', ['id'])
    op.create_index(
        'ix_item_earning_credits_handover_id', 'item_earning_credits', ['handover_id']
    )
    op.create_index(
        'ix_item_earning_credits_project_id', 'item_earning_credits', ['project_id']
    )
    op.create_index(
        'ix_item_earning_credits_contractor_id', 'item_earning_credits', ['contractor_id']
    )
    op.create_index('ix_item_earning_credits_item_id', 'item_earning_credits', ['item_id'])


def downgrade() -> None:
    op.drop_index('ix_item_earning_credits_item_id', table_name='item_earning_credits')
    op.drop_index('ix_item_earning_credits_contractor_id', table_name='item_earning_credits')
    op.drop_index('ix_item_earning_credits_project_id', table_name='item_earning_credits')
    op.drop_index('ix_item_earning_credits_handover_id', table_name='item_earning_credits')
    op.drop_index('ix_item_earning_credits_id', table_name='item_earning_credits')
    op.drop_table('item_earning_credits')

    op.drop_index('ix_contractor_handovers_happened_at', table_name='contractor_handovers')
    op.drop_index(
        'ix_contractor_handovers_to_contractor_id', table_name='contractor_handovers'
    )
    op.drop_index(
        'ix_contractor_handovers_from_contractor_id', table_name='contractor_handovers'
    )
    op.drop_index('ix_contractor_handovers_project_id', table_name='contractor_handovers')
    op.drop_index('ix_contractor_handovers_id', table_name='contractor_handovers')
    op.drop_table('contractor_handovers')

    # Per-contractor rate overrides have nowhere to go once the column is
    # dropped, and silently folding them into the default card would rewrite
    # what contractors are owed. Drop them; the default card is what survives.
    op.execute(sa.text('DELETE FROM project_rates WHERE contractor_id IS NOT NULL'))
    # An add-on-only row (NULL base rate) has no representation in the old
    # NOT NULL schema, and inventing a base price would change what someone is
    # owed. Drop those rows rather than guess.
    op.execute(sa.text('DELETE FROM project_rates WHERE price_paise IS NULL'))
    with op.batch_alter_table('project_rates', schema=None) as batch_op:
        batch_op.drop_index('ix_project_rates_contractor_id')
        batch_op.drop_constraint('fk_project_rates_contractor_id', type_='foreignkey')
        batch_op.alter_column('price_paise', existing_type=sa.Integer(), nullable=False)
        batch_op.drop_constraint('uq_project_rate', type_='unique')
        batch_op.create_unique_constraint(
            'uq_project_rate', ['project_id', 'item_kind', 'type_code']
        )
        batch_op.drop_column('contractor_id')

    with op.batch_alter_table('flats', schema=None) as batch_op:
        batch_op.drop_index('ix_flats_contractor_id')
        batch_op.drop_constraint('fk_flats_contractor_id', type_='foreignkey')
        batch_op.drop_column('contractor_id')

    with op.batch_alter_table('floors', schema=None) as batch_op:
        batch_op.drop_index('ix_floors_contractor_id')
        batch_op.drop_constraint('fk_floors_contractor_id', type_='foreignkey')
        batch_op.drop_column('contractor_id')
