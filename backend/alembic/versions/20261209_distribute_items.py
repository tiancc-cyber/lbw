"""一键分发内容条目表

Revision ID: 20261209_distribute_items
Revises: 20261209_social_douyin_publish
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "20261209_distribute_items"
down_revision = "20261209_social_douyin_publish"
branch_labels = None
depends_on = None


def _json_type():
    bind = op.get_bind()
    return sa.JSON().with_variant(mysql.JSON(), "mysql") if bind.dialect.name == "mysql" else sa.JSON()


def upgrade() -> None:
    op.create_table(
        "distribute_items",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=False),
        sa.Column("digest", sa.String(120), nullable=True),
        sa.Column("image_keys", _json_type(), nullable=False),
        sa.Column("tags", _json_type(), nullable=False),
        sa.Column("targets", _json_type(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("last_result", _json_type(), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_distribute_items_tenant_id", "distribute_items", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_distribute_items_tenant_id", table_name="distribute_items")
    op.drop_table("distribute_items")
