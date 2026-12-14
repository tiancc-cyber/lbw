"""公众号发布状态与发布历史（2026-12-07）。

本机 SQLite 由 init_db() 轻量补列；生产 MySQL 走本迁移。
新库若尚未建表则跳过，由 Base.metadata.create_all 负责初始结构。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261207_wechat_publish_history"
down_revision = None
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _has_column(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table("draft_articles"):
        return
    if not _has_column("draft_articles", "publish_status"):
        op.add_column(
            "draft_articles",
            sa.Column("publish_status", sa.String(16), nullable=False, server_default="pending"),
        )
    if not _has_column("draft_articles", "published_at"):
        op.add_column("draft_articles", sa.Column("published_at", sa.DateTime(), nullable=True))
    if not _has_column("draft_articles", "publish_count"):
        op.add_column(
            "draft_articles",
            sa.Column("publish_count", sa.Integer(), nullable=False, server_default="0"),
        )

    if not _has_table("wechat_publish_logs"):
        op.create_table(
            "wechat_publish_logs",
            sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
            sa.Column("tenant_id", sa.BigInteger(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
            sa.Column("article_id", sa.BigInteger(), nullable=True),
            sa.Column("article_title", sa.String(200), nullable=False),
            sa.Column("account_id", sa.BigInteger(), nullable=True),
            sa.Column("account_name", sa.String(100), nullable=False),
            sa.Column("success", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("draft_media_id", sa.String(200), nullable=True),
            sa.Column("created_by", sa.BigInteger(), nullable=True),
        )
        op.create_index("ix_wechat_publish_logs_tenant_id", "wechat_publish_logs", ["tenant_id"])
        op.create_index("ix_wechat_publish_logs_article_id", "wechat_publish_logs", ["article_id"])


def downgrade() -> None:
    if _has_table("wechat_publish_logs"):
        op.drop_table("wechat_publish_logs")
    if _has_table("draft_articles"):
        with op.batch_alter_table("draft_articles") as batch_op:
            for column in ("publish_count", "published_at", "publish_status"):
                if _has_column("draft_articles", column):
                    batch_op.drop_column(column)
