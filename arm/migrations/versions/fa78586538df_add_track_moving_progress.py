"""Add track moving progress

Revision ID: fa78586538df
Revises: dccfcec42505
Create Date: 2026-12-02 14:21:32.320631

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'fa78586538df'
down_revision = 'dccfcec42505'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('track',
                  sa.Column('move_progress', sa.Integer(), nullable=True, default=0)
                  )


def downgrade():
    op.drop_column('track', 'move_progress')
