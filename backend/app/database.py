"""数据库会话与多租户隔离。

所有查询自动注入 tenant_id 条件；写入时由服务端从登录态赋值，禁止客户端传参决定租户。
"""
from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker, with_loader_criteria

from .config import settings

# 当前请求的租户，由认证依赖注入
current_tenant_id: ContextVar[int | None] = ContextVar("current_tenant_id", default=None)


class Base(DeclarativeBase):
    pass


_db_url = settings.resolved_database_url
if _db_url.startswith("sqlite:///"):
    Path(_db_url[len("sqlite:///"):]).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    _db_url,
    echo=False,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False} if _db_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(Session, "do_orm_execute")
def _apply_tenant_filter(execute_state: Any) -> None:
    """SELECT 自动加 tenant_id 过滤；绕过时用 execution_options(skip_tenant_filter=True)。"""
    if not execute_state.is_select:
        return
    if execute_state.execution_options.get("skip_tenant_filter"):
        return
    # 优先从 session.info 取（HTTP 依赖注入可靠）；后台任务可回退到 ContextVar
    tenant_id = execute_state.session.info.get("tenant_id") or current_tenant_id.get()
    if tenant_id is None:
        return
    from .models.entities import (
        AuditLog,
        DeployTask,
        FileAccessRequest,
        FtpCredential,
        KnowledgeDoc,
        NewsArticle,
        SiteConfig,
        TenantMember,
        DraftArticle,
        WechatAccount,
        WechatPublishLog,
        SocialAccount,
        SocialPublishLog,
        DistributeItem,
    )

    tenant_entities = (
        TenantMember, SiteConfig, FtpCredential, AuditLog, NewsArticle, DeployTask,
        FileAccessRequest, KnowledgeDoc, WechatAccount, DraftArticle, WechatPublishLog,
        SocialAccount, SocialPublishLog, DistributeItem,
    )
    for entity in tenant_entities:
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                entity,
                lambda cls: (cls.tenant_id == tenant_id) & (cls.deleted_at.is_(None)),
                include_aliases=True,
            )
        )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """本机开发快捷建表 + 轻量补列；生产用 alembic upgrade head。"""
    from .models import entities  # noqa: F401

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    if "users" in tables:
        columns = {c["name"] for c in inspector.get_columns("users")}
        if "platform_role" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN platform_role VARCHAR(16) NOT NULL DEFAULT 'user'"))
    if "tenant_members" in tables:
        columns = {c["name"] for c in inspector.get_columns("tenant_members")}
        if "file_access" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE tenant_members ADD COLUMN file_access INTEGER NOT NULL DEFAULT 0"))
    # 轻量补列：老库升级到「按租户官网地址导入」版本
    additions = {
        "site_configs": {
            "source_path": "VARCHAR(500)",
            "site_url": "VARCHAR(255)",
        },
        "news_articles": {
            "source_file": "VARCHAR(500)",
            # 轻量补列：官网文件成为正文真源，库内只留索引与状态
            "source": "VARCHAR(16) NOT NULL DEFAULT 'manual'",
        },
        # 轻量补列：老库升级到「发布状态 + 发布历史」版本
        "draft_articles": {
            "publish_status": "VARCHAR(16) NOT NULL DEFAULT 'pending'",
            "published_at": "DATETIME",
            "publish_count": "INTEGER NOT NULL DEFAULT 0",
        },
        "social_accounts": {"extra_json": "JSON"},
        "social_publish_logs": {"platform": "VARCHAR(32) NOT NULL DEFAULT 'douyin'"},
        "distribute_items": {
            "body_format": "VARCHAR(8) NOT NULL DEFAULT 'md'",
            "cover_key": "VARCHAR(500)",
        },
    }
    for table, columns_to_add in additions.items():
        if table not in tables:
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        for column, column_type in columns_to_add.items():
            if column not in existing:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}"))
