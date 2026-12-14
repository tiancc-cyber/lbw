"""本机演示数据：平台超管、两个租户及成员、官网配置。"""
from __future__ import annotations

from getpass import getpass
import os

from app.config import settings
from app.core.security import hash_password
from app.database import SessionLocal, init_db
from app.models.entities import SiteConfig, Tenant, TenantMember, User

BRAND_LBW = {
    "brand_name": "陇八味",
    "site_name": "陇八味兰州牛肉面官网",
    "domain": "https://dstx-lbw.com",
    "site_url": "https://dstx-lbw.com",
    "source_path": "../../官网样式/陇八味官网-新版",
    "phone_1": "167 3932 7777",
    "phone_2": "167 8270 2222",
    "default_cover": "assets/news-header.webp",
}

BRAND_CXG = {
    "brand_name": "陈香贵",
    "site_name": "陈香贵兰州牛肉面官网",
    "domain": "https://chenxianggui.example.com",
    "phone_1": "400-888-6666",
    "default_cover": "assets/news-header.webp",
}


def _ensure_tenant(db, tenant_id: int, name: str, brand: dict) -> None:
    if db.query(Tenant).filter(Tenant.id == tenant_id).first() is None:
        db.add(Tenant(id=tenant_id, name=name, status=1))
    site = db.query(SiteConfig).filter(SiteConfig.tenant_id == tenant_id).first()
    if site is None:
        db.add(
            SiteConfig(
                tenant_id=tenant_id,
                site_name=brand["site_name"],
                domain=brand["domain"],
                site_url=brand.get("site_url"),
                target_path="site",
                source_path=brand.get("source_path"),
                brand_json=brand,
                status=1,
            )
        )
    else:
        # 只补空值，不覆盖用户后来配置的官网地址
        if not site.source_path and brand.get("source_path"):
            site.source_path = brand["source_path"]
        if not site.site_url and brand.get("site_url"):
            site.site_url = brand["site_url"]


def _ensure_user(db, account: str, password: str, display_name: str, platform_role: str = "user") -> User:
    user = db.query(User).filter(User.account == account).first()
    if user is None:
        user = User(
            account=account,
            password_hash=hash_password(password),
            display_name=display_name,
            platform_role=platform_role,
            status=1,
        )
        db.add(user)
        db.flush()
    else:
        user.platform_role = platform_role
        user.status = 1
    return user


def _ensure_member(db, user_id: int, tenant_id: int, role: str) -> None:
    if db.query(TenantMember).filter(
        TenantMember.user_id == user_id, TenantMember.tenant_id == tenant_id
    ).first() is None:
        db.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=role))


def main() -> None:
    if settings.production:
        raise RuntimeError("禁止在生产环境初始化演示数据")
    password = os.environ.get("OPS_TEST_PASSWORD") if settings.app_env == "test" else None
    if not password:
        password = getpass("设置新建的本地演示账号密码（至少 12 个字符） ")
    if len(password.strip()) < 12 or len(password.encode()) > 72:
        raise SystemExit("密码长度无效")
    init_db()
    db = SessionLocal()

    _ensure_tenant(db, 1, "陇八味", BRAND_LBW)
    _ensure_tenant(db, 2, "陈香贵", BRAND_CXG)

    admin = _ensure_user(db, "admin", password, "陇八味管理员")
    editor = _ensure_user(db, "editor", password, "内容编辑")
    viewer = _ensure_user(db, "viewer", password, "只读用户")
    cxg_admin = _ensure_user(db, "chenxianggui", password, "陈香贵管理员")
    super_admin = _ensure_user(db, "superadmin", password, "平台超管", "super_admin")

    _ensure_member(db, admin.id, 1, "owner")
    _ensure_member(db, editor.id, 1, "editor")
    _ensure_member(db, viewer.id, 1, "viewer")
    _ensure_member(db, cxg_admin.id, 2, "owner")
    # 超管不加入任何租户，靠 platform_role 跨租户访问

    db.commit()
    db.close()
    print("本地演示数据已就绪，已有账号保留原密码。")


if __name__ == "__main__":
    main()
