"""add intake_calls for AI usage limits

Revision ID: b7d2e4f91c03
Revises: a3c1e7d29b40
Create Date: 2026-12-01 11:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7d2e4f91c03'
down_revision = 'a3c1e7d29b40'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'intake_calls',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('intake_calls', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_intake_calls_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_intake_calls_created_at'), ['created_at'], unique=False)


def downgrade():
    with op.batch_alter_table('intake_calls', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_intake_calls_created_at'))
        batch_op.drop_index(batch_op.f('ix_intake_calls_user_id'))
    op.drop_table('intake_calls')
