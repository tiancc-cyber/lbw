"""租户官网文件地址：资讯导入与文件管理共用同一份配置。

地址存在 site_configs.source_path，生产环境可以是服务器上的绝对路径；
本机开发填相对 backend 目录的路径（如 ../../陇八味官网-新版/陇八味官网-新版）。
未配置时明确报错，避免把 A 客户的官网资讯误导入 B 客户。
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from ..config import settings
from ..models.entities import SiteConfig, FtpCredential
from ..schemas.dto import SiteConfigOut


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
    root = check_site_root(db, tenant_id, value)
    if settings.production and not source_ready(root):
        raise ValueError("官网文件尚未就绪，请先在官网配置中核对工作目录")
    return root


def site_root_label(db: Session, tenant_id: int, fallback: str = "官网站点根目录") -> str:
    site = db.query(SiteConfig).filter(SiteConfig.tenant_id == tenant_id).first()
    path = (site.source_path or "").strip() if site else ""
    return path or fallback


def local_target_path(db: Session, site: SiteConfig) -> str:
    # 旧库给每个租户填的默认值都是 site。保留首个站点的位置，其余按租户拆开。
    path = Path((site.target_path or "site").strip("/"))
    if ".." in path.parts or not path.parts:
        raise ValueError("本机部署目录无效")
    first = db.query(SiteConfig.id).execution_options(skip_tenant_filter=True).order_by(SiteConfig.id).first()
    if first and site.id != first.id:
        path = Path("tenants") / str(site.tenant_id) / path
    elif path.parts[0] == "tenants":
        raise ValueError("本机部署目录与租户专用目录重叠")
    root = settings.path(settings.deploy_local_dir).resolve()
    if (root / path).resolve() != root / path:
        raise ValueError("部署目录不能使用符号链接")
    return path.as_posix()


def allocate_source(db: Session, tenant_id: int) -> str | None:
    if not settings.production:
        return None
    path = settings.path(settings.site_source_dir).resolve() / f"tenant-{tenant_id}"
    if path.exists() or path.is_symlink():
        return None  # 不自动认领已有文件
    try:
        return str(check_site_root(db, tenant_id, str(path)))
    except ValueError:
        return None


def source_ready(root: Path) -> bool:
    return all((root / rel).is_file() and (root / rel).resolve().is_relative_to(root)
               for rel in ("index.html", "news/index.html", "css/style.css"))


def mounted(target: Path) -> bool:
    try:
        mounts = Path("/proc/self/mountinfo").read_text().splitlines()
        return any(line.split()[4].replace(r"\040", " ") == str(target) for line in mounts)
    except OSError:
        return target.is_mount()


def describe_site(db: Session, site: SiteConfig) -> SiteConfigOut:
    info = SiteConfigOut.model_validate(site)
    info.deploy_driver = settings.deploy_driver
    try:
        if site.source_path:
            info.source_ready = source_ready(check_site_root(db, site.tenant_id, site.source_path))
        if info.deploy_driver == "local":
            target = settings.path(settings.deploy_local_dir).resolve() / local_target_path(db, site)
            info.destination = str(target)
            mode = "mounted" if mounted(target) else "preview"
        else:
            ftp = db.query(FtpCredential).execution_options(skip_tenant_filter=True).filter_by(
                tenant_id=site.tenant_id, status=1, deleted_at=None).first()
            mode = "ftp" if ftp and ftp.host and ftp.password_enc else "ftp_pending"
        if info.source_ready and site.status == 1:
            info.deploy_state = mode
    except (ValueError, OSError, RuntimeError):
        info.deploy_state = "invalid"
    return info
