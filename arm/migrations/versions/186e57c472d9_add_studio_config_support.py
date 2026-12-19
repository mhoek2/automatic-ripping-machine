"""Add studio config support

Revision ID: 186e57c472d9
Revises: 6a0f3699837d
Create Date: 2026-12-19 09:57:27.989816

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '186e57c472d9'
down_revision = '6a0f3699837d'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('config',
                sa.Column('STUDIO_MODE', sa.Boolean(), nullable=True)
                  )

def downgrade():
    op.drop_column('config', 'STUDIO_MODE')
