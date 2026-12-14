"""发布日志加 platform 列（多平台分发）

Revision ID: 20261211_publish_log_platform
Revises: 20261211_social_extra_json
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261211_publish_log_platform"
down_revision = "20261211_social_extra_json"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "social_publish_logs",
        sa.Column("platform", sa.String(32), nullable=False, server_default="douyin"),
    )


def downgrade() -> None:
    op.drop_column("social_publish_logs", "platform")
