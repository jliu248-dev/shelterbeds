"""add shelter location and pets

Revision ID: a3c1e7d29b40
Revises: 1fd906fd363f
Create Date: 2026-11-29 12:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a3c1e7d29b40'
down_revision = '1fd906fd363f'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('shelters', schema=None) as batch_op:
        batch_op.add_column(sa.Column('latitude', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('longitude', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('pets_allowed', sa.Boolean(), nullable=True))


def downgrade():
    with op.batch_alter_table('shelters', schema=None) as batch_op:
        batch_op.drop_column('pets_allowed')
        batch_op.drop_column('longitude')
        batch_op.drop_column('latitude')
