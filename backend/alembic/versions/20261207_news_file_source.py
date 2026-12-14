"""资讯正文以官网文件为真源：新增来源标记（status=4 表示已下架）。

库内 body_md/body_html 对已上线资讯留空，不复制正文。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261207_news_file_source"
down_revision = "20261207_wechat_publish_history"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _has_column(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table("news_articles"):
        return
    if not _has_column("news_articles", "source"):
        op.add_column(
            "news_articles",
            sa.Column("source", sa.String(16), nullable=False, server_default="manual"),
        )
    # 已上线资讯不再在库里保留正文副本；文件才是真源，详情接口按需读文件
    op.execute("UPDATE news_articles SET body_md = '', body_html = NULL WHERE status >= 3")


def downgrade() -> None:
    if _has_table("news_articles") and _has_column("news_articles", "source"):
        with op.batch_alter_table("news_articles") as batch_op:
            batch_op.drop_column("source")
