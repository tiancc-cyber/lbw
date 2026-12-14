"""抖音图文发布：账号表与发布历史（2026-12-09）。

本机 SQLite 由 init_db() 的 create_all 建表；生产 MySQL 走本迁移。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261209_social_douyin_publish"
down_revision = "20261207_news_file_source"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("social_accounts"):
        op.create_table(
            "social_accounts",
            sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
            sa.Column("tenant_id", sa.BigInteger(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
            sa.Column("platform", sa.String(32), nullable=False, server_default="douyin"),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("account_key", sa.String(100), nullable=False),
            sa.Column("cookie_enc", sa.Text(), nullable=True),
            sa.Column("status", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("cookie_status", sa.String(16), nullable=False, server_default="unknown"),
            sa.Column("last_login_at", sa.DateTime(), nullable=True),
            sa.Column("last_check_at", sa.DateTime(), nullable=True),
            sa.Column("remark", sa.String(500), nullable=True),
            sa.Column("created_by", sa.BigInteger(), nullable=True),
            sa.UniqueConstraint("tenant_id", "platform", "account_key", name="uq_social_account_key"),
        )
        op.create_index("ix_social_accounts_tenant_id", "social_accounts", ["tenant_id"])

    if not _has_table("social_publish_logs"):
        op.create_table(
            "social_publish_logs",
            sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
            sa.Column("tenant_id", sa.BigInteger(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
            sa.Column("account_id", sa.BigInteger(), nullable=True),
            sa.Column("account_name", sa.String(100), nullable=False),
            sa.Column("title", sa.String(100), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("image_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tags", sa.String(200), nullable=True),
            sa.Column("success", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("created_by", sa.BigInteger(), nullable=True),
        )
        op.create_index("ix_social_publish_logs_tenant_id", "social_publish_logs", ["tenant_id"])
        op.create_index("ix_social_publish_logs_account_id", "social_publish_logs", ["account_id"])


def downgrade() -> None:
    if _has_table("social_publish_logs"):
        op.drop_table("social_publish_logs")
    if _has_table("social_accounts"):
        op.drop_table("social_accounts")
