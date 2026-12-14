"""平台品牌与租户品牌的统一取值。

平台品牌属于平台自己（存 platform_settings 单例行），与任何租户无关；
租户品牌来自该租户的 site.brand_json。两者严格分离，避免超管平台视角
误显示某个客户的官网名称。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models.entities import PlatformSetting, SiteConfig, Tenant

DEFAULT_PLATFORM_BRANDING = {
    "platform_name": "内容运营平台",
    "logo_url": "",
    "primary_color": "#2563eb",
}
DEFAULT_TENANT_BRANDING_NAME = "客户运营后台"


def get_platform_branding(db: Session) -> dict:
    row = db.query(PlatformSetting).filter(PlatformSetting.id == 1).first()
    data = dict(row.data or {}) if row else {}
    return {
        "platform_name": data.get("platform_name") or DEFAULT_PLATFORM_BRANDING["platform_name"],
        "logo_url": data.get("logo_url") or "",
        "primary_color": data.get("primary_color") or DEFAULT_PLATFORM_BRANDING["primary_color"],
    }


def save_platform_branding(db: Session, payload: dict) -> dict:
    row = db.query(PlatformSetting).filter(PlatformSetting.id == 1).first()
    if row is None:
        row = PlatformSetting(id=1, data={})
        db.add(row)
    merged = dict(row.data or {})
    for key in ("platform_name", "logo_url", "primary_color"):
        if key in payload and payload[key] is not None:
            merged[key] = payload[key]
    row.data = merged
    db.commit()
    return get_platform_branding(db)


def get_tenant_branding(db: Session, tenant_id: int) -> dict:
    site = db.query(SiteConfig).filter(SiteConfig.tenant_id == tenant_id).first()
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    brand = (site.brand_json or {}) if site else {}
    return {
        # 后台左上角显示的是后台品牌名，绝不回退到官网 site_name
        "platform_name": (
            brand.get("platform_name")
            or brand.get("brand_name")
            or (tenant.name if tenant else None)
            or DEFAULT_TENANT_BRANDING_NAME
        ),
        "logo_url": brand.get("logo_url") or "",
        "primary_color": brand.get("primary_color") or DEFAULT_PLATFORM_BRANDING["primary_color"],
    }
