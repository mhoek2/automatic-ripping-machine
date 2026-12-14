"""Update track progress meta to default to minus one

Revision ID: 7608424e142c
Revises: bf0b82bbc5ad
Create Date: 2026-12-14 11:57:38.442035

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7608424e142c'
down_revision = 'bf0b82bbc5ad'
branch_labels = None
depends_on = None


def upgrade():
    for column in ('makemkv_progress', 'move_progress', 'transcode_progress'):
        op.execute(f"UPDATE track SET {column} = -1 WHERE {column} IS NULL OR {column} = 0")


def downgrade():
    for column in ('makemkv_progress', 'move_progress', 'transcode_progress'):
        op.execute(f"UPDATE track SET {column} = 0 WHERE {column} = -1")
