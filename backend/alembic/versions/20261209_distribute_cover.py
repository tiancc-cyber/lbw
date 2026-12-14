"""一键分发内容条目增加公众号封面图

Revision ID: 20261209_distribute_cover
Revises: 20261209_distribute_body_format
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261209_distribute_cover"
down_revision = "20261209_distribute_body_format"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("distribute_items", sa.Column("cover_key", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("distribute_items", "cover_key")
