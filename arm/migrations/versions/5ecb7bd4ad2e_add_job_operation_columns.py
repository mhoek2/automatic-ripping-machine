"""Add job operation columns

Revision ID: 5ecb7bd4ad2e
Revises: 1833c0c384f2
Create Date: 2026-12-05 12:04:41.888589

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '5ecb7bd4ad2e'
down_revision = '1833c0c384f2'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('job',
                  sa.Column('operation_stage', sa.String(length=256), nullable=True)
                  )
    op.add_column('job',
                  sa.Column('operation_progress', sa.Integer(), nullable=True, default=0)
                  )

def downgrade():
    op.drop_column('job', 'operation_stage')
    op.drop_column('job', 'operation_progress')
