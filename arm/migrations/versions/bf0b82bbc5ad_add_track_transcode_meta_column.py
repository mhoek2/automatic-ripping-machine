"""Add track transcode_meta column

Revision ID: bf0b82bbc5ad
Revises: 0a78e855e14b
Create Date: 2026-12-11 10:48:18.201535

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'bf0b82bbc5ad'
down_revision = '0a78e855e14b'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('track',
                  sa.Column('transcode_meta', sa.JSON())
                  )


def downgrade():
    op.drop_column('track', 'transcode_meta')