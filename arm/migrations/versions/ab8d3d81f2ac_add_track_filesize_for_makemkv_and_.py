"""Add track filesize for makemkv and transcoding

Revision ID: ab8d3d81f2ac
Revises: 7608424e142c
Create Date: 2026-12-16 09:44:43.107831

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'ab8d3d81f2ac'
down_revision = '7608424e142c'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('track',
                  sa.Column('makemkv_filesize', sa.BigInteger(), nullable=True, default=0)
                  )
    op.add_column('track',
                  sa.Column('transcode_filesize', sa.BigInteger(), nullable=True, default=0)
                  )

def downgrade():
    op.drop_column('track', 'makemkv_filesize')
    op.drop_column('track', 'transcode_filesize')
