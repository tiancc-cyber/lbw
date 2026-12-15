"""API 出入参模型。FTP 明文密码只进不出。"""
from __future__ import annotations

from datetime import datetime

from typing import Annotated
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic_core import PydanticCustomError

PASSWORD_MIN = 8
PASSWORD_MAX_BYTES = 72


def validate_new_password(value: str) -> str:
    if len(value.strip()) < PASSWORD_MIN:
        raise PydanticCustomError("password_short", f"密码至少 {PASSWORD_MIN} 位")
    if len(value.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise PydanticCustomError("password_long", f"密码不能超过 {PASSWORD_MAX_BYTES} 字节")
    return value


NewPassword = Annotated[str, AfterValidator(validate_new_password), Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX_BYTES)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginRequest(BaseModel):
    account: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    tenants: list[int]
    current_tenant: int | None = None
    platform_role: str = "user"
    display_name: str | None = None
    is_super_admin: bool = False


class TenantSwitchRequest(BaseModel):
    tenant_id: int


class ArticleCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    body_md: str = Field(min_length=1)
    category: str = "品牌动态"
    summary: str | None = None
    cover_key: str | None = None
    source_file: str | None = None
    publish_date: datetime | None = None
    layout_key: str = "standard"
    sort_weight: int = 0


class ArticleUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    body_md: str | None = None
    category: str | None = None
    summary: str | None = None
    cover_key: str | None = None
    source_file: str | None = None
    publish_date: datetime | None = None
    layout_key: str | None = None
    sort_weight: int | None = None


class ArticlePreviewRequest(BaseModel):
    """官网样式预览入参：与编辑器表单同构，不落库、不写文件。"""
    title: str = Field(min_length=1, max_length=255)
    body_md: str = Field(min_length=1)
    category: str = "品牌动态"
    summary: str | None = None
    cover_key: str | None = None
    publish_date: datetime | None = None
    slug: str | None = None
    article_id: int | None = None


class ArticleOut(ORMModel):
    editor_images: dict[str, str] = Field(default_factory=dict)
    cover_url: str | None = None
    sync_message: str | None = None
    id: int
    slug: str
    title: str
    category: str
    summary: str | None
    cover_key: str | None
    source_file: str | None = None
    publish_date: datetime | None
    body_md: str  # 官网真源时为空串，编辑时由 /articles/{id} 从源文件读取
    body_html: str | None
    layout_key: str
    status: int
    sort_weight: int
    source: str = "manual"  # site / manual
    tenant_id: int | None = None
    tenant_name: str | None = None
    created_at: datetime
    updated_at: datetime


class SiteConfigCreate(BaseModel):
    site_name: str
    domain: str | None = None
    site_url: str | None = None
    target_path: str | None = None
    source_path: str | None = None
    brand_json: dict = Field(default_factory=dict)


class SiteConfigUpdate(BaseModel):
    site_name: str | None = None
    domain: str | None = None
    site_url: str | None = None
    target_path: str | None = None
    source_path: str | None = None
    brand_json: dict | None = None


class SiteConfigOut(ORMModel):
    tenant_id: int
    deploy_driver: str = ""
    deploy_state: str = "pending"
    destination: str | None = None
    source_ready: bool = False
    id: int
    site_name: str
    domain: str | None
    site_url: str | None = None
    target_path: str | None
    source_path: str | None = None
    brand_json: dict
    template_key: str
    status: int


class FtpCredentialCreate(BaseModel):
    host: str
    port: int = 21
    username: str
    password: str = Field(min_length=1)
    remote_path: str = "/"


class FtpCredentialUpdate(BaseModel):
    host: str | None = None
    port: int | None = None
    username: str | None = None
    password: str | None = None  # 不填则保留原密码
    remote_path: str | None = None


class FtpCredentialOut(ORMModel):
    id: int
    host: str
    port: int
    username: str
    remote_path: str
    key_version: int
    password_set: bool
    password_updated_at: datetime | None
    status: int


class DeployTaskOut(ORMModel):
    id: int
    status: str
    file_count: int
    error_msg: str | None
    deployed_at: datetime | None
    created_at: datetime


# ===== 平台管理（超管） =====
class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class TenantUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    status: int | None = Field(default=None, ge=1, le=2)


class TenantOut(ORMModel):
    id: int
    name: str
    status: int
    user_count: int = 0
    article_count: int = 0
    deploy_count: int = 0
    created_at: datetime


class UserCreate(BaseModel):
    account: str = Field(min_length=1, max_length=128)
    password: NewPassword
    display_name: str | None = None
    platform_role: str = "user"
    tenant_id: int | None = None
    tenant_role: str = "viewer"


class UserUpdate(BaseModel):
    display_name: str | None = None
    status: int | None = Field(default=None, ge=1, le=2)
    platform_role: str | None = None
    password: NewPassword | None = None


class UserOut(ORMModel):
    id: int
    account: str
    display_name: str | None
    platform_role: str
    status: int
    created_at: datetime
    tenants: list[dict] = []


class TenantAssignment(BaseModel):
    tenant_id: int
    role: str = "viewer"


class OverviewOut(BaseModel):
    tenant_count: int
    user_count: int
    article_count: int
    deploy_count: int
    active_tenant_count: int
    online_article_count: int


class PasswordChange(BaseModel):
    old_password: str
    new_password: NewPassword


class CustomerSummary(BaseModel):
    tenant_id: int
    name: str
    status: int
    site_name: str | None = None
    domain: str | None = None
    brand_name: str | None = None
    deploy_state: str = "pending"
    ftp_configured: bool = False
    ftp_host: str | None = None
    user_count: int = 0
    article_count: int = 0
    online_count: int = 0
    draft_count: int = 0
    deploy_count: int = 0
    success_deploy_count: int = 0
    last_article_at: datetime | None = None
    last_deploy_at: datetime | None = None


class CustomerConfigOut(BaseModel):
    tenant_id: int
    tenant_name: str
    site: SiteConfigOut | None = None
    ftp: FtpCredentialOut | None = None
    members: list[dict] = []


class TenantUserCreate(BaseModel):
    account: str = Field(min_length=1, max_length=128)
    password: NewPassword
    display_name: str | None = None
    role: str = "viewer"


class MemberPasswordReset(BaseModel):
    new_password: NewPassword


class TenantUserOut(ORMModel):
    can_manage: bool = False
    can_reset: bool = False
    is_self: bool = False
    id: int
    account: str
    display_name: str | None
    status: int
    role: str
    file_access: int = 0


class FileAccessApply(BaseModel):
    reason: str = Field(default="", max_length=500)


class FileAccessStatusOut(BaseModel):
    super_admin: bool
    allowed: bool
    granted: bool
    role: str
    can_apply: bool
    request: dict | None = None


class FileAccessRequestOut(ORMModel):
    id: int
    tenant_id: int
    tenant_name: str = ""
    user_id: int
    account: str = ""
    display_name: str | None = None
    reason: str | None = None
    status: str
    review_note: str | None = None
    reviewer_id: int | None = None
    reviewed_at: datetime | None = None
    created_at: datetime


class BrandingUpdate(BaseModel):
    platform_name: str | None = None
    logo_url: str | None = None
    primary_color: str | None = None


class TenantBrandingUpdate(BaseModel):
    platform_name: str | None = None
    logo_url: str | None = None
    primary_color: str | None = None


class KnowledgeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    category: str = "其他"
    content_md: str = Field(min_length=1)
    keywords: list[str] = Field(default_factory=list)
    status: int = 1


class KnowledgeUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = None
    content_md: str | None = None
    keywords: list[str] | None = None
    status: int | None = None


class KnowledgeOut(ORMModel):
    id: int
    tenant_id: int
    title: str
    category: str
    content_md: str
    keywords: list = []
    status: int
    source: str
    created_by: int | None = None
    created_by_name: str | None = None
    tenant_name: str | None = None
    created_at: datetime
    updated_at: datetime


# ===== 微信公众号配置与一键发布 =====
class WechatAccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    app_id: str = Field(min_length=1, max_length=100)
    app_secret: str = Field(min_length=1, max_length=200)
    remark: str | None = None
    status: int = 1


class WechatAccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    app_id: str | None = Field(default=None, min_length=1, max_length=100)
    app_secret: str | None = Field(default=None, max_length=200)  # 留空表示保留原密钥
    remark: str | None = None
    status: int | None = None


class WechatAccountOut(ORMModel):
    id: int
    tenant_id: int
    name: str
    app_id: str
    remark: str | None = None
    status: int
    secret_set: bool = False  # 只告诉前端是否已配置密钥，绝不回显
    tenant_name: str | None = None
    created_at: datetime
    updated_at: datetime


class DraftArticleCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    author: str | None = None
    digest: str | None = None
    content_html: str = Field(min_length=1)
    cover_key: str | None = None
    status: int = 1


class DraftArticleUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    author: str | None = None
    digest: str | None = None
    content_html: str | None = None
    cover_key: str | None = None
    status: int | None = None


class DraftArticleOut(ORMModel):
    id: int
    tenant_id: int
    title: str
    author: str | None = None
    digest: str | None = None
    content_html: str
    cover_key: str | None = None
    cover_url: str | None = None
    status: int
    publish_status: str = "pending"  # pending / published / partial / failed
    published_at: datetime | None = None
    publish_count: int = 0
    tenant_name: str | None = None
    created_at: datetime
    updated_at: datetime


class PublishLogOut(ORMModel):
    id: int
    tenant_id: int
    article_id: int | None = None
    article_title: str
    account_id: int | None = None
    account_name: str
    success: int
    error: str | None = None
    draft_media_id: str | None = None
    created_by: int | None = None
    tenant_name: str | None = None
    created_at: datetime


class PublishRequest(BaseModel):
    article_ids: list[int] = Field(min_length=1)
    account_ids: list[int] = Field(min_length=1)


class SocialAccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    platform: str | None = Field(default=None, description="平台标识，留空默认 douyin；可选值见 social_upload.PLATFORMS")
    cookie_json: str = Field(default="", description="可选：留空则建号后走扫码登录")
    remark: str | None = None
    status: int = 1
    extra: dict[str, str] = Field(
        default_factory=dict,
        description="平台专属扩展字段（如雪球/大鱼号的 expected_name），服务端按平台白名单过滤",
    )


class SocialAccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    cookie_json: str | None = Field(default=None, description="留空表示保留原 cookie")
    remark: str | None = None
    status: int | None = None
    extra: dict[str, str] | None = Field(default=None, description="平台专属扩展字段；留空表示保留原值")


class SocialAccountOut(ORMModel):
    login_notice: str | None = None
    id: int
    tenant_id: int
    platform: str
    name: str
    account_key: str
    status: int
    cookie_set: bool = False  # 只回显是否已配置，绝不回传 cookie 内容
    cookie_status: str = "unknown"
    last_login_at: datetime | None = None
    last_check_at: datetime | None = None
    remark: str | None = None
    extra_json: dict | None = None  # 平台专属字段回显（如期望昵称），cookie 永不回显
    tenant_name: str | None = None
    created_at: datetime
    updated_at: datetime


class SocialPublishRequest(BaseModel):
    account_id: int
    title: str = Field(min_length=1, max_length=20, description="抖音图文标题最多 20 字")
    note: str = Field(default="", max_length=2000)
    image_keys: list[str] = Field(min_length=1, max_length=35)
    tags: list[str] = Field(default_factory=list, max_length=10)
    publish_at: str | None = Field(default=None, max_length=16, description="定时时间 YYYY-MM-DD HH:mm，留空立即发布")


class SocialPublishLogOut(ORMModel):
    platform: str
    id: int
    tenant_id: int
    account_id: int | None = None
    account_name: str
    title: str
    note: str | None = None
    image_count: int
    tags: str | None = None
    success: int
    error: str | None = None
    created_by: int | None = None
    tenant_name: str | None = None
    created_at: datetime


class DistributeRequest(BaseModel):
    """一次内容、多平台多账号分发。"""

    title: str = Field(min_length=1, max_length=200)
    body_html: str = Field(min_length=1, description="富文本正文（公众号用原文，抖音自动转纯文本）")
    digest: str | None = Field(default=None, max_length=120)
    image_keys: list[str] = Field(default_factory=list, max_length=35)
    tags: list[str] = Field(default_factory=list, max_length=10)
    wechat_account_ids: list[int] = Field(default_factory=list)
    douyin_account_ids: list[int] = Field(default_factory=list)
    douyin_publish_at: str | None = Field(default=None, max_length=16, description="抖音定时时间，留空立即发布")


class DistributeItem(BaseModel):
    platform: str
    account_id: int
    account_name: str
    success: bool
    error: str | None = None
    detail: str | None = None
    publish_at: str | None = None
    item_id: int | None = None
    item_title: str | None = None


class DistributeOut(BaseModel):
    total: int
    succeeded: int
    results: list[DistributeItem]


class DistributeTargetIn(BaseModel):
    mode: str | None = Field(default=None, pattern=r"^(article|video|image)$")
    declaration: str | None = Field(default=None, max_length=40)
    source_url: str | None = Field(default=None, max_length=1000)
    video_key: str | None = Field(default=None, max_length=300)
    platform: str = Field(max_length=32, description="平台标识：wechat 或 social_upload.PLATFORMS 中的社交平台")
    account_id: int
    publish_at: str | None = Field(default=None, max_length=16, description="定时发布时间 YYYY-MM-DD HH:mm（抖音、小红书和视频号支持）")


class DistributeItemCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body_html: str = Field(min_length=1, description="正文原文（Markdown 或 HTML）")
    body_format: str = Field(default="md", pattern=r"^(md|html)$")
    digest: str | None = Field(default=None, max_length=120)
    cover_key: str | None = Field(default=None, max_length=500)
    image_keys: list[str] = Field(default_factory=list, max_length=35)
    tags: list[str] = Field(default_factory=list, max_length=10)
    targets: list[DistributeTargetIn] = Field(default_factory=list)


class DistributeItemUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body_html: str | None = Field(default=None, min_length=1)
    body_format: str | None = Field(default=None, pattern=r"^(md|html)$")
    digest: str | None = Field(default=None, max_length=120)
    cover_key: str | None = Field(default=None, max_length=500)
    image_keys: list[str] | None = Field(default=None, max_length=35)
    tags: list[str] | None = Field(default=None, max_length=10)
    targets: list[DistributeTargetIn] | None = None


class DistributeItemOut(ORMModel):
    id: int
    tenant_id: int
    title: str
    body_html: str
    body_format: str = "md"
    digest: str | None = None
    cover_key: str | None = None
    cover_url: str | None = None
    image_keys: list[str]
    image_urls: list[str] = Field(default_factory=list)
    tags: list[str]
    targets: list[dict]
    status: str
    last_result: list[dict] | None = None
    created_by: int | None = None
    created_at: datetime
    updated_at: datetime


class DistributeRunOut(BaseModel):
    total: int
    succeeded: int
    skipped: int
    results: list[DistributeItem]


class DistributePreviewIn(BaseModel):
    body_html: str = Field(default="")
    body_format: str = Field(default="md", pattern=r"^(md|html)$")
