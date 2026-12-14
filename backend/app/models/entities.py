"""一期数据模型。所有业务表带 tenant_id，查询自动过滤。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from ..database import Base


class BigIntPK(BigInteger):
    """MySQL 用 BIGINT；SQLite 下退化为 INTEGER 以支持自增主键。"""


@compiles(BigIntPK, "sqlite")
def _compile_bigint_pk_sqlite(type_, compiler, **kw) -> str:  # noqa: ANN001
    return "INTEGER"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TenantScoped(TimestampMixin):
    """所有租户数据表的公共基类。"""

    @declared_attr
    def tenant_id(cls) -> Mapped[int]:
        return mapped_column(BigInteger, nullable=False, index=True)


class Tenant(TimestampMixin, Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1正常 2停用


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    account: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    platform_role: Mapped[str] = mapped_column(String(16), default="user", nullable=False)  # super_admin / user
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class TenantMember(TenantScoped, Base):
    __tablename__ = "tenant_members"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_tenant_user"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # owner/admin/editor/viewer
    # 文件管理是高危能力，默认关闭；仅超管审批通过后才授予。
    file_access: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class FileAccessRequest(TenantScoped, Base):
    """客户管理员向平台超管申请文件管理权限的审批单。"""

    __tablename__ = "file_access_requests"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)  # pending/approved/rejected
    review_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SiteConfig(TenantScoped, Base):
    __tablename__ = "site_configs"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_site_tenant"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    site_name: Mapped[str] = mapped_column(String(128), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    target_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 官网文件根目录（本机绝对路径或相对 backend 目录）；资讯导入、文件管理都读这里
    source_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # 官网对外访问地址，发布后的详情页链接据此生成
    site_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    brand_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    template_key: Mapped[str] = mapped_column(String(64), default="generic-news", nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class FtpCredential(TenantScoped, Base):
    __tablename__ = "ftp_credentials"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_ftp_tenant"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, default=21, nullable=False)
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    password_enc: Mapped[str] = mapped_column(Text, nullable=False)
    remote_path: Mapped[str] = mapped_column(String(255), default="/", nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class AuditLog(TenantScoped, Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    actor_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    result: Mapped[str] = mapped_column(String(16), default="success", nullable=False)


class NewsArticle(TenantScoped, Base):
    __tablename__ = "news_articles"
    __table_args__ = (UniqueConstraint("tenant_id", "slug", name="uq_article_slug"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), default="品牌动态", nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cover_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    publish_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    body_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 资讯在官网源文件里的相对路径，如 news/xxx.html；导入自动写入，新建可手填
    source_file: Mapped[str | None] = mapped_column(String(500), nullable=True)
    layout_key: Mapped[str] = mapped_column(String(64), default="standard", nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1草稿 2待同步 3已上线 4已下架
    sort_weight: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # site=官网文件为真源（库内 body_md/body_html 留空）；manual=后台草稿，发布时写成官网文件
    source: Mapped[str] = mapped_column(String(16), default="manual", nullable=False)


class DeployTask(TenantScoped, Base):
    __tablename__ = "deploy_tasks"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    site_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    package_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    file_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    credential_key_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_msg: Mapped[str | None] = mapped_column(Text, nullable=True)
    deployed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PlatformSetting(Base):
    """平台级单例配置（id=1），不属于任何租户：平台后台名称、Logo、主题色。"""

    __tablename__ = "platform_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class KnowledgeDoc(TenantScoped, Base):
    """企业知识库条目（GEO 品牌事实库）：企业只能看自己的，超管可看全部。

    内容以 Markdown 为真源；keywords 用于生成式引擎检索时的关键词命中。
    """

    __tablename__ = "knowledge_docs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="其他", nullable=False, index=True)
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    keywords: Mapped[list] = mapped_column(JSON, default=list, nullable=False)  # ["牛肉面","公司简介"]
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1启用 0停用
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source: Mapped[str] = mapped_column(String(64), default="manual", nullable=False)  # manual / import


class WechatAccount(TenantScoped, Base):
    """微信公众号白名单配置：企业各自维护，AppSecret 加密存储不回显。"""

    __tablename__ = "wechat_accounts"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # 自定义名称，发布时供选择
    app_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    app_secret_enc: Mapped[str] = mapped_column(Text, nullable=False)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1启用 0停用
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class DraftArticle(TenantScoped, Base):
    """一键发布的待发文章：HTML 正文为真源，封面可选（缺省时取正文首图）。"""

    __tablename__ = "draft_articles"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    author: Mapped[str | None] = mapped_column(String(100), nullable=True)
    digest: Mapped[str | None] = mapped_column(String(500), nullable=True)
    content_html: Mapped[str] = mapped_column(Text, nullable=False)
    cover_key: Mapped[str | None] = mapped_column(String(500), nullable=True)  # 本地存储 key
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1启用 0停用
    publish_status: Mapped[str] = mapped_column(
        String(16), default="pending", nullable=False, index=True
    )  # pending / published / partial / failed（仅反映最近一次发布）
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 最近一次成功时间
    publish_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 累计成功送达篇次
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class WechatPublishLog(TenantScoped, Base):
    """发布历史：每次发布按「文章 × 公众号」追加一条；文章物理删除后仍保留标题快照。"""

    __tablename__ = "wechat_publish_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    article_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    article_title: Mapped[str] = mapped_column(String(200), nullable=False)
    account_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    account_name: Mapped[str] = mapped_column(String(100), nullable=False)
    success: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_media_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class SocialAccount(TenantScoped, Base):
    """抖音等浏览器自动化账号：cookie（storage_state JSON）加密入库，绝不回显。"""

    __tablename__ = "social_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "platform", "account_key", name="uq_social_account_key"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(32), default="douyin", nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # 展示用自定义名称
    account_key: Mapped[str] = mapped_column(String(100), nullable=False)  # 工具里的 --account，含租户前缀
    cookie_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1启用 0停用
    cookie_status: Mapped[str] = mapped_column(
        String(16), default="unknown", nullable=False
    )  # unknown / valid / invalid
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # 平台专属扩展字段：如雪球/大鱼号的 expected_name（登录后校验页头昵称，防登错号）
    extra_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class SocialPublishLog(TenantScoped, Base):
    """社交平台发布历史：账号 × 一次发布一条，失败原因保留；platform 区分抖音/小红书/快手等。"""

    __tablename__ = "social_publish_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(32), default="douyin", nullable=False)
    account_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    account_name: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tags: Mapped[str | None] = mapped_column(String(200), nullable=True)
    success: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class DistributeItem(TenantScoped, Base):
    """一键分发内容条目：先上传内容，再逐条后选平台与账号；一键发布按内容各自目标投递。"""

    __tablename__ = "distribute_items"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False)  # 正文原文：md 或 html
    body_format: Mapped[str] = mapped_column(String(8), default="md", nullable=False)  # md / html
    digest: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cover_key: Mapped[str | None] = mapped_column(String(500), nullable=True)  # 公众号封面图，留空回退正文首图
    image_keys: Mapped[list] = mapped_column(JSON, default=list, nullable=False)  # 存储对象 key 列表
    tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # targets: [{"platform": "wechat|douyin", "account_id": int}]，可多选、可后改
    targets: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="draft", nullable=False
    )  # draft / published / partial / failed
    last_result: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 最近一次发布结果矩阵
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
