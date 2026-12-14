"""发布编排：渲染 → 打包 → 部署 → 回写状态。"""
from __future__ import annotations

import shutil
import tempfile
from threading import RLock
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal
from ..deploy import get_deploy_target
from ..deploy.local import LocalDeployTarget
from ..models.entities import (
    AuditLog,
    DeployTask,
    FtpCredential,
    NewsArticle,
    SiteConfig,
)
from ..storage import get_storage
from . import renderer
from .content import materialize_body_images
from .news_source import archive_root, article_root, safe_slug
from .sitemap_sync import sync_sitemap
from .site_source import site_root_for_tenant
from ..core.security import decrypt_credential


# 同一进程内的请求与定时重试需按顺序读取、生成并提交同一站点的索引。
_site_lock = RLock()


def build_package(
    db: Session, articles: list[NewsArticle], brand: dict, out_dir: Path,
    source_root: Path | None = None, *, remove_slug: str | None = None,
) -> int:
    """渲染静态包并把封面图放进 assets/；正文优先读官网文件，不回写数据库。"""
    items = []
    indexes_only = remove_slug is not None
    storage = None if indexes_only else get_storage()
    assets = out_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    news_images = out_dir / "news" / "images"
    news_images.mkdir(parents=True, exist_ok=True)
    for article in articles:
        item = renderer.article_dict(article)
        if not article.slug or safe_slug(article.slug) != article.slug or article.slug == "index":
            raise ValueError("资讯文件名无效")
        item["skip_detail"] = indexes_only or (settings.deploy_driver == "ftp" and article.status == 3)
        if not item["skip_detail"]:
            if article.source_file:
                if not source_root:
                    raise ValueError("请配置官网文件根目录")
                detail_root = article_root(source_root, article).resolve()
                path = (detail_root / article.source_file).resolve()
                if not path.is_relative_to(detail_root) or not path.is_file():
                    raise ValueError(f"缺少资讯源文件：{article.slug}")
                detail = path.read_text(encoding="utf-8")
                if "article-body" not in detail and 'http-equiv="refresh"' not in detail.lower():
                    raise ValueError(f"无法读取资讯正文：{article.slug}")
                item["detail_html"] = materialize_body_images(
                    detail, news_images, storage, tenant_id=article.tenant_id)
            elif item["body_html"]:
                item["body_html"] = materialize_body_images(
                    item["body_html"], news_images, storage, tenant_id=article.tenant_id)
            else:
                raise ValueError(f"缺少资讯正文：{article.slug}")
        cover = article.cover_key
        if cover is None and source_root and (source_root / f"news/images/thumbs/{article.slug}.jpg").is_file():
            cover = f"{article.slug}.jpg"
        if cover:
            filename = Path(cover).name
            if cover.startswith(f"covers/{article.tenant_id}/") and ".." not in Path(cover).parts:
                if not item["skip_detail"]:
                    (assets / filename).write_bytes(storage.read(cover))
            elif source_root and (source_root / "news/images/thumbs" / filename).is_file():
                item["cover_file"] = f"images/thumbs/{filename}"
            elif not source_root or not (source_root / "assets" / filename).is_file():
                item["cover_file"] = None
        items.append(item)
    # sitemap 以官网源文件为基线，只重排 news 区块（其余全站 URL 不动）
    sync_sitemap(source_root, items, brand, out_dir, remove_slug=remove_slug)
    return renderer.render_package(items, brand, out_dir, source_root)


def _ftp_credential(db: Session, tenant_id: int) -> dict | None:
    row = db.query(FtpCredential).filter(FtpCredential.status == 1).first()
    if not row:
        return None
    return {
        "host": row.host,
        "port": row.port,
        "username": row.username,
        "password": decrypt_credential(row.password_enc, tenant_id),
        "remote_path": row.remote_path,
    }


def _destination(db: Session, site: SiteConfig) -> tuple[str, dict | None]:
    if settings.deploy_driver != "ftp":
        # 旧库给每个租户填的默认值都是 site。保留首个站点的位置，其余按租户拆开。
        path = Path((site.target_path or "site").strip("/"))
        if ".." in path.parts or not path.parts:
            raise ValueError("本机部署目录无效")
        first = db.query(SiteConfig.id).execution_options(skip_tenant_filter=True).order_by(SiteConfig.id).first()
        if first and site.id != first.id:
            path = Path("tenants") / str(site.tenant_id) / path
        elif path.parts[0] == "tenants":
            raise ValueError("本机部署目录与租户专用目录重叠")
        return path.as_posix(), None
    credential = _ftp_credential(db, site.tenant_id)
    if not credential:
        raise ValueError("请先配置当前租户的 FTP 凭据")
    # 兼容早期只设置部署目标路径、FTP 目标目录沿用默认值 / 的站点。
    remote = (credential.get("remote_path") or "").strip()
    if remote in ("", "/"):
        remote = (site.target_path or remote).strip()
    if not remote or ".." in remote.split("/") or any(c in remote for c in "\r\n"):
        raise ValueError("请检查官网 FTP 目标目录")
    return remote, credential


def _offline_pages(db: Session, tenant_id: int) -> list[str]:
    """切换部署目标后，旧服务器可能仍有已下架文章的详情。"""
    if settings.deploy_driver != "ftp":
        return []
    slugs = db.query(NewsArticle.slug).filter(
        NewsArticle.tenant_id == tenant_id, NewsArticle.status == 4, NewsArticle.deleted_at.is_(None)
    ).all()
    pages = []
    for (slug,) in slugs:
        if not slug or safe_slug(slug) != slug or slug.lower() == "index":
            raise ValueError("下架资讯文件名无效")
        pages.append(f"news/{slug}.html")
    return pages


def execute_deploy(task_id: int, tenant_id: int) -> None:
    """执行一个部署任务；失败保留上一版。供同步调用与调度器共用。"""
    with _site_lock:
        _execute_deploy(task_id, tenant_id)


def _execute_deploy(task_id: int, tenant_id: int) -> None:
    db = SessionLocal()
    db.info["tenant_id"] = tenant_id
    task = db.query(DeployTask).filter(DeployTask.id == task_id).first()
    if task is None or task.status == "success":
        db.close()
        return
    task.status = "running"
    db.commit()

    tmp_root = Path(tempfile.mkdtemp(prefix="content-ops-"))
    try:
        site = db.query(SiteConfig).filter(SiteConfig.status == 1).with_for_update().first()
        if site is None:
            raise RuntimeError("未配置官网信息")
        articles = (
            db.query(NewsArticle)
            .filter(NewsArticle.status.in_((2, 3)))
            .order_by(NewsArticle.publish_date.desc(), NewsArticle.id.desc())
            .all()
        )
        source_root = site_root_for_tenant(db, tenant_id).resolve()
        file_count = build_package(db, articles, site.brand_json or {}, tmp_root, source_root)

        target = get_deploy_target()
        remote, credential = _destination(db, site)
        remove = _offline_pages(db, tenant_id)
        files = {path.relative_to(tmp_root).as_posix(): path.read_bytes()
                 for path in tmp_root.rglob("*") if path.is_file()}
        # 回写站点索引、待发布详情与新上传的图片。其他已上线的详情保留原文件。
        pending = {f"news/{a.slug}.html" for a in articles if a.status == 2}
        site_files = {rel: data for rel, data in files.items()
                      if rel in pending or rel in ("index.html", "news/index.html", "sitemap.xml")
                      or rel.startswith(("assets/", "news/images/"))}
        if settings.deploy_driver == "local":
            # 本机预览目录首次使用时也需要官网静态资源。
            destination = settings.path(settings.deploy_local_dir) / remote.strip("/")
            for folder in ("css", "js", "assets", "news/images", "about"):
                for path in (source_root / folder).rglob("*"):
                    if not path.is_file() or path.name.startswith(".") or path.is_symlink():
                        continue
                    rel = path.relative_to(source_root).as_posix()
                    if rel not in files and not (destination / rel).exists():
                        files[rel] = path.read_bytes()
        with LocalDeployTarget(source_root).staged_patch("", site_files, []):
            uploaded = target.patch(remote, files, remove, credential)

            for article in articles:
                if article.status == 2:
                    article.status = 3
            task.status = "success"
            task.file_count = uploaded or file_count
            task.deployed_at = datetime.utcnow()
            task.error_msg = None
            db.add(AuditLog(tenant_id=tenant_id, actor_id=None, action="deploy.success",
                            detail={"task_id": task_id, "files": task.file_count}, ip="system"))
            db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        task = db.query(DeployTask).filter(DeployTask.id == task_id).first()
        if task:
            task.status = "failed"
            task.error_msg = str(exc)[:1000]
            db.commit()
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
        db.close()


def offline_incremental(article_id: int, tenant_id: int, actor_id: int | None = None) -> int:
    """归档原稿，移除官网及部署端详情，并同步三处索引。重复下架可修复旧版残留。"""
    with _site_lock, SessionLocal() as db, tempfile.TemporaryDirectory(prefix="ops-offline-") as tmp:
        db.info["tenant_id"] = tenant_id
        site = db.query(SiteConfig).filter(SiteConfig.status == 1).with_for_update().first()
        if site is None:
            raise ValueError("未配置官网信息")
        article = db.get(NewsArticle, article_id)
        if not article or article.status not in (3, 4):
            raise ValueError("资讯未上线，请刷新列表")
        if not article.slug or safe_slug(article.slug) != article.slug or article.slug == "index":
            raise ValueError("资讯文件名无效")
        online = (db.query(NewsArticle)
                  .filter(NewsArticle.status == 3, NewsArticle.id != article_id)
                  .order_by(NewsArticle.publish_date.desc(), NewsArticle.id.desc()).all())
        root = site_root_for_tenant(db, tenant_id).resolve()
        rel = f"news/{article.slug}.html"
        if article.source_file and article.source_file != rel:
            raise ValueError("源文件地址与资讯路径不一致")
        archive = archive_root(article).resolve()
        if archive.is_relative_to(root):
            raise ValueError("下架归档目录必须在官网目录外")
        original = root / rel
        if original.is_symlink() or not original.resolve().is_relative_to(root):
            raise ValueError("资讯文件路径越界")
        if article.status == 3 or not (archive / rel).is_file():
            if not original.is_file():
                raise ValueError("找不到可归档的官网详情文件")
            LocalDeployTarget(archive).patch("", {rel: original.read_bytes()}, [])
        article.source_file = rel
        out = Path(tmp)
        build_package(db, online, site.brand_json or {}, out, root, remove_slug=article.slug)
        files = {rel: (out / rel).read_bytes() for rel in ("news/index.html", "index.html", "sitemap.xml")
                 if (out / rel).is_file()}
        remote, credential = _destination(db, site)
        article.status = 4
        db.add(AuditLog(tenant_id=tenant_id, actor_id=actor_id, action="article.offline",
                        detail={"article_id": article_id, "slug": article.slug}, ip=""))
        db.flush()
        remove = _offline_pages(db, tenant_id) or [rel]
        with LocalDeployTarget(root).staged_patch("", files, [rel]):
            count = get_deploy_target().patch(remote, files, remove, credential)
            db.commit()
            return count


def create_deploy_task(tenant_id: int, site_id: int, run_sync: bool = True) -> int:
    db = SessionLocal()
    db.info["tenant_id"] = tenant_id
    task = DeployTask(tenant_id=tenant_id, site_id=site_id, status="pending")
    db.add(task)
    db.commit()
    task_id = task.id
    db.close()

    if run_sync:
        execute_deploy(task_id, tenant_id)
    return task_id


def retry_failed_tasks() -> None:
    """调度器兜底：重试失败任务。"""
    db = SessionLocal()
    try:
        # 后台任务无 HTTP 上下文，按租户逐一扫
        rows = db.query(DeployTask.tenant_id, DeployTask.id).filter(DeployTask.status == "failed").all()
        pairs = [(tenant_id, task_id) for tenant_id, task_id in rows]
    finally:
        db.close()
    for tenant_id, task_id in pairs:
        execute_deploy(task_id, tenant_id)

