"""一键分发正文支持 Markdown/HTML 格式标记

Revision ID: 20261209_distribute_body_format
Revises: 20261209_distribute_items
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261209_distribute_body_format"
down_revision = "20261209_distribute_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "distribute_items",
        sa.Column("body_format", sa.String(8), nullable=False, server_default="md"),
    )


def downgrade() -> None:
    op.drop_column("distribute_items", "body_format")
