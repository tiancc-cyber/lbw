"""测试隔离：所有用例跑在独立临时 SQLite 上，绝不读写本地开发库。

背景（2026-12-10 事故）：此前测试直接连 data/content_ops.db，
test_wechat.py 等文件的 _cleanup() 会整表硬删 wechat_accounts /
draft_articles / social_accounts 等，把用户在开发库刚保存的数据清掉。

方案：conftest 顶层、在导入任何 app 模块之前把 DATABASE_URL 指到
临时目录里的独立测试库；pydantic-settings 中环境变量优先级高于 .env，
因此开发库从此与测试完全隔离。各测试文件的 _cleanup() 仍生效，
只是清的是测试库自己。
"""
from __future__ import annotations

import base64
import os
import tempfile
import secrets
from pathlib import Path

_TEST_DIR = Path(tempfile.mkdtemp(prefix="content-ops-pytest-"))
os.environ["APP_ENV"] = "test"
TEST_PASSWORD = os.environ["OPS_TEST_PASSWORD"] = secrets.token_urlsafe(24)
os.environ["CREDENTIAL_ENCRYPTION_KEY"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
os.environ["JWT_SECRET"] = secrets.token_urlsafe(48)
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_DIR / 'test.db').as_posix()}"

os.environ["NEWS_ARCHIVE_DIR"] = str(_TEST_DIR / "news-archive")
os.environ["DEPLOY_DRIVER"] = "local"
os.environ["DEPLOY_LOCAL_DIR"] = str(_TEST_DIR / "deploy")
os.environ["STORAGE_DRIVER"] = "local"
os.environ["STORAGE_LOCAL_DIR"] = str(_TEST_DIR / "storage")

import pytest  # noqa: E402

from app.database import SessionLocal, init_db  # noqa: E402
from app.models.entities import FileAccessRequest, SiteConfig, TenantMember  # noqa: E402


def _reset() -> None:
    init_db()  # 全新测试库首个用例时建表；init_db 幂等，之后是空操作
    db = SessionLocal()
    try:
        db.query(FileAccessRequest).delete()
        db.query(TenantMember).update({TenantMember.file_access: 0})
        db.commit()
    finally:
        db.close()


@pytest.fixture(autouse=True)
def reset_file_access():
    _reset()
    yield
    _reset()


# ===== 自包含官网站点 =====
# 背景（2026-12-11）：此前 import-site / file-manager / smoke 测试直接依赖工作区里的
# 「陇八味官网」真实目录；该目录被外部改动（gaokao-free-noodles.html 丢失且无 git）后
# 这批测试全挂。改为在 tmp_path 生成最小站点并把租户 1 的 source_path 指过去，
# 测试不再读写真实官网文件。
SITE_SLUGS = [
    "public-welfare-record",
    "store-manager-award",
    "food-safety-list",
    "gansu-procurement",
    "gaokao-free-noodles",
]

_SITE_DETAILS: dict[str, tuple[str, str]] = {
    "public-welfare-record": ("陇八味公益行动记录", "三万箱物资驰援灾区一线"),
    "store-manager-award": ("店长大赛一等奖", "凭真才实学把奖项拿回家"),
    "food-safety-list": ("食品安全白名单", "二十六家门店全部达标上墙"),
    "gansu-procurement": ("甘肃产地采购计划", "产地直采辣椒与花牛苹果"),
    "gaokao-free-noodles": ("高考季考生免费吃面", "面向考生的服务，考点门店凭准考证免费续面"),
}

_PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def build_fake_site(root: Path) -> Path:
    """生成最小官网结构：news 列表+详情、assets、首页。"""
    news = root / "news"
    news.mkdir(parents=True, exist_ok=True)
    for slug, (title, body) in _SITE_DETAILS.items():
        page = (
            '<!doctype html><html><head><meta charset="utf-8">'
            f'<meta name="description" content="{body}陇八味品牌资讯"></head><body>'
            '<span class="article-cat">品牌动态</span><time datetime="2026-06-01"></time>'
            f"<h1>{title}</h1>"
            f'<div class="article-body"><p>{body}</p></div></body></html>'
        )
        (news / f"{slug}.html").write_text(page, encoding="utf-8")
    (news / "index.html").write_text(
        '<!doctype html><html><body><ul class="news-list"></ul></body></html>', encoding="utf-8"
    )
    assets = root / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "brand-logo.png").write_bytes(_PNG_1PX)
    (root / "index.html").write_text("<!doctype html><html><body>home</body></html>", encoding="utf-8")
    # sitemap 基线：含全站栏目 + 一条旧 news，供 sitemap 同步测试保留非 news 条目
    (root / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        '  <url><loc>https://dstx-lbw.com/</loc><priority>1.0</priority></url>\n'
        '  <url><loc>https://dstx-lbw.com/stores/index.html</loc><priority>0.9</priority></url>\n'
        '  <url><loc>https://dstx-lbw.com/news/</loc><priority>1.0</priority></url>\n'
        '  <url><loc>https://dstx-lbw.com/news/old-news.html</loc><priority>0.7</priority></url>\n'
        '</urlset>\n',
        encoding="utf-8",
    )
    return root


@pytest.fixture
def fake_site_root(tmp_path) -> Path:
    """把租户 1 的官网根目录指向临时站点；测试结束恢复原配置。"""
    root = build_fake_site(tmp_path / "site")
    db = SessionLocal()
    original: str | None = None
    try:
        site = db.query(SiteConfig).filter(SiteConfig.tenant_id == 1).first()
        if site is not None:
            original = site.source_path
            site.source_path = str(root)
        else:
            # site_name 为 NOT NULL 字段，缺失会在 commit 时抛 IntegrityError
            db.add(SiteConfig(tenant_id=1, site_name="测试站点", source_path=str(root)))
        db.commit()
    finally:
        db.close()
    yield root
    db = SessionLocal()
    try:
        site = db.query(SiteConfig).filter(SiteConfig.tenant_id == 1).first()
        if site is not None:
            site.source_path = original
            db.commit()
    finally:
        db.close()
