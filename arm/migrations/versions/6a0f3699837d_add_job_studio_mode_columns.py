"""Add job studio mode columns

Revision ID: 6a0f3699837d
Revises: ab8d3d81f2ac
Create Date: 2026-12-17 10:23:33.866255

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '6a0f3699837d'
down_revision = 'ab8d3d81f2ac'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('job',
                  sa.Column('studio_start', sa.Boolean(), nullable=True)
                  )
    op.add_column('job',
                  sa.Column('studio_meta', sa.JSON())
                  )

def downgrade():
    op.drop_column('job', 'studio_start')
    op.drop_column('job', 'studio_meta')