"""Add consumed date to batch

Revision ID: b9e4c2d7a5f1
Revises: a8d3f6c1e2b4
"""
from alembic import op
import sqlalchemy as sa

revision = "b9e4c2d7a5f1"
down_revision = "a8d3f6c1e2b4"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("batch", sa.Column("consumed_date", sa.Date(), nullable=True))


def downgrade():
    op.drop_column("batch", "consumed_date")
