"""租户官网文件地址：资讯导入与文件管理共用同一份配置。

地址存在 site_configs.source_path，生产环境可以是服务器上的绝对路径；
本机开发填相对 backend 目录的路径（如 ../../陇八味官网-新版/陇八味官网-新版）。
未配置时明确报错，避免把 A 客户的官网资讯误导入 B 客户。
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from ..config import settings
from ..models.entities import SiteConfig


def check_site_root(db: Session, tenant_id: int, value: str) -> Path:
    root = settings.path(value).resolve()
    if settings.production:
        base = settings.path(settings.site_source_dir).resolve()
        if root == base or not root.is_relative_to(base):
            raise ValueError("官网必须使用 SITE_SOURCE_DIR 下独立的租户子目录")
    others = db.query(SiteConfig.source_path).execution_options(skip_tenant_filter=True).filter(
        SiteConfig.tenant_id != tenant_id, SiteConfig.deleted_at.is_(None), SiteConfig.source_path.isnot(None))
    for (other,) in others:
        if other:
            path = settings.path(other).resolve()
            if root.is_relative_to(path) or path.is_relative_to(root):
                raise ValueError("官网目录与其他租户重叠，请联系平台管理员分配独立目录")
    return root


def site_root_for_tenant(db: Session, tenant_id: int) -> Path:
    site = db.query(SiteConfig).filter(SiteConfig.tenant_id == tenant_id).first()
    value = (site.source_path or "").strip() if site else ""
    if not value:
        raise ValueError("该租户未配置官网文件地址，请先在官网配置中填写「官网文件根目录」")
    return check_site_root(db, tenant_id, value)


def site_root_label(db: Session, tenant_id: int, fallback: str = "官网站点根目录") -> str:
    site = db.query(SiteConfig).filter(SiteConfig.tenant_id == tenant_id).first()
    path = (site.source_path or "").strip() if site else ""
    return path or fallback
