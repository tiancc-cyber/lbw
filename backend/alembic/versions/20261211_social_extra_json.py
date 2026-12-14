"""社交账号平台扩展字段 extra_json

Revision ID: 20261211_social_extra_json
Revises: 20261209_distribute_items
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "20261211_social_extra_json"
down_revision = "20261209_distribute_cover"
branch_labels = None
depends_on = None


def _json_type():
    bind = op.get_bind()
    return sa.JSON().with_variant(mysql.JSON(), "mysql") if bind.dialect.name == "mysql" else sa.JSON()


def upgrade() -> None:
    op.add_column("social_accounts", sa.Column("extra_json", _json_type(), nullable=True))


def downgrade() -> None:
    op.drop_column("social_accounts", "extra_json")
