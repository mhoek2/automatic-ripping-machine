"""Add track makemkv_progress column

Revision ID: 1833c0c384f2
Revises: fa78586538df
Create Date: 2026-12-03 14:48:51.475392

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '1833c0c384f2'
down_revision = 'fa78586538df'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('track',
                  sa.Column('makemkv_progress', sa.Integer(), nullable=True, default=0)
                  )


def downgrade():
    op.drop_column('track', 'makemkv_progress')
