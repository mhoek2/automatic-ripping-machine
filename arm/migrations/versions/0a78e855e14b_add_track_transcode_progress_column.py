"""Add track transcode progress column

Revision ID: 0a78e855e14b
Revises: 5ecb7bd4ad2e
Create Date: 2026-12-10 10:13:10.094977

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0a78e855e14b'
down_revision = '5ecb7bd4ad2e'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('track',
                  sa.Column('transcode_progress', sa.Integer(), nullable=True, default=0)
                  )


def downgrade():
    op.drop_column('track', 'transcode_progress')
