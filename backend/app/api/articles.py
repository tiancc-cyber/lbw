"""资讯管理 API。超管平台视角可跨租户查看/导入，普通用户只见自己租户。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html import escape
import jwt
from bs4 import BeautifulSoup
from pathlib import Path
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .media import check_media_access, check_upload_refs
from ..core.deps import is_super_admin, require_scope_role, require_tenant, resolve_scope
from ..core.security import decode_access_token
from ..database import get_db
from ..models.entities import DeployTask, AuditLog, NewsArticle, SiteConfig, Tenant
from ..schemas.dto import ArticleCreate, ArticleOut, ArticlePreviewRequest, ArticleUpdate
from ..config import settings
from ..storage import get_storage
from ..services import renderer
from ..services.content import make_slug, make_summary, render_site_body
from ..services.deploy_service import create_deploy_task, offline_incremental
from ..services.news_source import archive_root, article_root, read_article_body, safe_slug, write_article_detail
from ..services.site_import import import_site_articles
from ..services.site_source import describe_site, site_root_for_tenant

router = APIRouter(prefix="/api/articles", tags=["articles"])

ALL_ROLES = ("owner", "admin", "editor", "viewer")
WRITE_ROLES = ("owner", "admin", "editor")

# 预览静态资源白名单：只放行官网目录内的样式、脚本与图片，杜绝任意文件读取
PREVIEW_FILE_EXTS = {".css", ".js", ".webp", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".ico", ".woff", ".woff2"}


def _as_out(db: Session, rows: list[NewsArticle]) -> list[ArticleOut]:
    """补上租户名称，平台视角列表才能区分不同平台的资讯。"""
    ids = {r.tenant_id for r in rows}
    names = {}
    if ids:
        names = {
            t.id: t.name
            for t in db.scalars(
                select(Tenant).execution_options(skip_tenant_filter=True).where(Tenant.id.in_(ids))
            ).all()
        }
    return [
        ArticleOut.model_validate(row).model_copy(
            update={"tenant_name": names.get(row.tenant_id, "")}
        )
        for row in rows
    ]


def _site_for(db: Session, tenant_id: int) -> SiteConfig | None:
    return db.query(SiteConfig).filter(SiteConfig.tenant_id == tenant_id).first()


def _one_out(db: Session, article: NewsArticle) -> ArticleOut:
    """详情按需从官网文件补正文；列表只带元数据，不把正文搬回数据库。"""
    data = ArticleOut.model_validate(article)
    if not article.body_md and article.source_file:
        try:
            root = site_root_for_tenant(db, article.tenant_id)
        except ValueError:
            root = None
        if root is not None:
            body_html, body_md = read_article_body(article_root(root, article), article.source_file)
            data = data.model_copy(update={"body_html": body_html, "body_md": body_md})
    tenant = db.scalar(
        select(Tenant).execution_options(skip_tenant_filter=True).where(Tenant.id == article.tenant_id)
    )
    token = _asset_token(article.tenant_id)
    images = {}
    for img in BeautifulSoup(data.body_html or "", "html.parser").select("img[src]"):
        src = img["src"]
        if src.startswith(("images/", "../assets/")):
            path = src[3:] if src.startswith("../") else f"news/{src}"
            images[src] = _preview_file_url(path, token, article.tenant_id)
    cover = article.cover_key
    if cover is None and article.source == "site":
        site = _site_for(db, article.tenant_id)
        if site and site.source_path:
            thumb = f"{article.slug}.jpg"
            if (settings.path(site.source_path) / "news/images/thumbs" / thumb).is_file():
                cover = thumb
                data = data.model_copy(update={"cover_key": cover})
    cover_url = None
    if cover:
        if cover.startswith("covers/"):
            cover_url = get_storage().url(cover)
        else:
            path = f"news/images/thumbs/{Path(cover).name}"
            site = _site_for(db, article.tenant_id)
            if site and site.source_path and not (settings.path(site.source_path) / path).is_file():
                path = f"assets/{Path(cover).name}"
            cover_url = _preview_file_url(path, token, article.tenant_id)
    return data.model_copy(update={"tenant_name": tenant.name if tenant else "",
                                   "editor_images": images, "cover_url": cover_url})


@router.get("", response_model=list[ArticleOut])
def list_articles(
    status: int | None = Query(default=None),
    tenant_id: int | None = Query(default=None, description="超管可指定某个平台"),
    all: bool = Query(default=False, description="超管平台视角：查看全部平台的资讯"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_tenant),
):
    if all:
        if not is_super_admin(ctx):
            raise HTTPException(status_code=403, detail="仅平台管理员可查看全部平台资讯")
        stmt = select(NewsArticle).execution_options(skip_tenant_filter=True)
        if tenant_id is not None:
            stmt = stmt.where(NewsArticle.tenant_id == tenant_id)
        if status is not None:
            stmt = stmt.where(NewsArticle.status == status)
        rows = db.scalars(stmt.order_by(NewsArticle.publish_date.desc(), NewsArticle.id.desc())).all()
        return _as_out(db, list(rows))

    # 指定租户时把全局租户过滤切过去；普通用户传别人的 tenant_id 会被拒绝
    ctx = resolve_scope(tenant_id, ctx, db)
    query = db.query(NewsArticle).order_by(NewsArticle.publish_date.desc(), NewsArticle.id.desc())
    if status is not None:
        query = query.filter(NewsArticle.status == status)
    return _as_out(db, query.all())


@router.post("/import-site", summary="从指定租户官网 news 目录导入已有资讯")
def import_site(
    force: bool = Query(default=False, description="是否覆盖已存在的同 slug 资讯"),
    ctx: dict = Depends(require_scope_role(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    """按 slug 去重导入该租户自己官网的资讯，保留原 URL 与正文，默认不覆盖后台已编辑内容。"""
    try:
        result = import_site_articles(db, ctx["tenant_id"], force=force)
        result["tenant_id"] = ctx["tenant_id"]
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# 官网样式预览：编辑器里粘贴的内容，按官网模板渲染成完整详情页 HTML 预览，
# 不落库、不写官网文件。资源走 /preview-file 带令牌加载，保证样式与线上一致。
# 注意：/preview 与 /preview-file 必须注册在 /{article_id} 之前，否则路径会被
# 当成 int 解析失败而 422。
# ---------------------------------------------------------------------------

def _asset_token(tenant_id: int) -> str:
    # 资源链接只授予当前站点短期读取权限，不能作为后台登录凭据。
    return jwt.encode({"aud": "news-preview", "tenants": [tenant_id],
                       "exp": datetime.now(timezone.utc) + timedelta(hours=2)},
                      settings.jwt_secret, algorithm="HS256")


def _preview_file_url(path: str, token: str, tenant_id: int) -> str:
    return (
        f"/api/articles/preview-file?path={quote(path, safe='')}"
        f"&t={quote(token, safe='')}&tid={tenant_id}"
    )


def _rewrite_for_preview(html_text: str, token: str, tenant_id: int) -> str:
    """模板与正文里的相对资源路径改写为预览文件接口；站内页面链接置为 #。"""

    def tpl(m):  # 模板骨架 ../css|../assets|../js
        return f'{m.group(1)}{_preview_file_url(m.group(2), token, tenant_id)}"'

    html_text = re.sub(r'(href=")\.\./((?:css|js)/[^"]+)"', tpl, html_text)
    html_text = re.sub(r'(src=")\.\./((?:assets|js)/[^"]+)"', tpl, html_text)

    def body_src(m):  # 正文相对图片（news/ 下相对路径）
        raw = m.group(2)
        if raw.startswith(("http://", "https://", "/", "data:", "#")):
            return m.group(0)
        rel = raw[3:] if raw.startswith("../") else f"news/{raw}"
        return f'{m.group(1)}{_preview_file_url(rel, token, tenant_id)}"'

    html_text = re.sub(r'(src=")([^"]+)"', body_src, html_text)

    def href(m):  # 站内页面跳转在预览里无意义，一律置 #
        raw = m.group(2)
        if raw.startswith(("http://", "https://", "/", "#", "mailto:", "tel:", "javascript:", "data:")):
            return m.group(0)
        return f'{m.group(1)}#"'

    html_text = re.sub(r'(href=")([^"]+)"', href, html_text)
    return html_text


def _preview_context(t: str, tid: int, db: Session) -> None:
    """预览资源接口鉴权：令牌来自查询串（iframe 静态请求带不了 Header）。"""
    try:
        try:
            payload = jwt.decode(t, settings.jwt_secret, algorithms=["HS256"], audience="news-preview")
        except jwt.MissingRequiredClaimError:
            payload = decode_access_token(t)
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=401, detail="预览令牌无效或已过期") from None
    tenants = [int(v) for v in payload.get("tenants", [])]
    if payload.get("role") != "super_admin" and tid not in tenants:
        raise HTTPException(status_code=403, detail="无权访问该平台官网资源")


@router.post("/preview", summary="按官网模板渲染详情页预览（不落库、不写文件）")
def preview_article(
    payload: ArticlePreviewRequest,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITE_ROLES)),
):
    token = _asset_token(ctx["tenant_id"])
    site = _site_for(db, ctx["tenant_id"])
    check_upload_refs(ctx["tenant_id"], payload.body_md, payload.cover_key)
    body_html = _render(payload.body_md, payload.title)
    if payload.article_id:
        existing = db.get(NewsArticle, payload.article_id)
        if not existing or existing.tenant_id != ctx["tenant_id"]:
            raise HTTPException(404, "资讯不存在")
        if existing.source == "site":
            source = _one_out(db, existing)
            if source.body_html:
                body_html = source.body_html
    try:
        root = site_root_for_tenant(db, ctx["tenant_id"])
    except ValueError:
        root = None
    if not site or not root or not (root / "css/style.css").is_file():
        # 未接入独立官网的租户仍可编辑草稿，不加载任何其他站点的资源。
        return {"html": (
            '<!doctype html><meta charset="utf-8"><style>body{max-width:840px;margin:24px auto;'
            'padding:0 24px;font:16px/1.9 sans-serif;overflow-wrap:anywhere;color:#26354a}'
            'aside{font-size:14px;background:#f2f6fb;padding:10px 14px}img{max-width:100%}'
            '.statement-links{display:none}.chapter-number{color:#a37941;font-size:28px}'
            '.statement-faq{border-left:2px solid #c8a45c;padding:0 18px}</style>'
            '<body><aside>当前为草稿预览。请联系平台管理员配置本租户的官网目录和样式后再发布。</aside>'
            f'<h1>{escape(payload.title)}</h1><article class="article-body">{body_html}</article></body>'
        )}
    summary = payload.summary or make_summary(body_html)
    item = {
        "slug": safe_slug(payload.slug or "") or make_slug(payload.publish_date),
        "title": payload.title,
        "category": payload.category or "品牌动态",
        "summary": summary,
        "cover_file": Path(payload.cover_key).name if payload.cover_key else None,
        "publish_date": payload.publish_date or datetime.utcnow(),
        "body_html": body_html,
    }
    html_text = renderer.render_detail_html(item, renderer.site_brand(site, root))
    html_text = re.sub(r"<script\b.*?</script>", "", html_text, flags=re.S | re.I)
    style = """<meta name="referrer" content="no-referrer"><style>
    .body-preview .site-header,.body-preview .site-footer,.body-preview .directory-hero-photo,
    .body-preview .article-hero .crumb,.body-preview .article-hero p,
    .body-preview .article-hero .eyebrow,.body-preview .article-hero::before{display:none!important}
    .body-preview .article-hero{background:transparent;margin:0;padding:0;min-height:0}
    .body-preview .article-hero .wrap{padding:24px 0 0;min-height:0}
    .body-preview .article-hero .page-hero-copy{width:100%;color:var(--ink)}
    .body-preview .article-hero h1{font-size:26px;color:var(--ink);margin:0;overflow-wrap:anywhere}
    .body-preview .page-body{padding:14px 0 32px}
    .body-preview .wrap{width:calc(100% - 48px);max-width:840px;padding-inline:0}
    .body-preview .article-meta{margin-bottom:22px}
    </style>"""
    html_text = html_text.replace("</head>", style + "</head>")
    return {"html": _rewrite_for_preview(html_text, token, ctx["tenant_id"])}


@router.get("/preview-file", summary="预览用官网静态资源（样式/脚本/图片，限官网目录内）")
def preview_file(
    request: Request,
    path: str,
    t: str = Query(..., description="登录令牌"),
    tid: int = Query(..., description="平台 ID"),
    db: Session = Depends(get_db),
):
    _preview_context(t, tid, db)
    check_media_access(request, db, tid)
    rel = Path(path)
    if rel.is_absolute() or ".." in rel.parts or rel.suffix.lower() not in PREVIEW_FILE_EXTS:
        raise HTTPException(status_code=400, detail="路径不合法")
    try:
        root = site_root_for_tenant(db, tid)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    full = (root / rel).resolve()
    if not full.is_relative_to(root.resolve()):
        raise HTTPException(status_code=400, detail="路径越界")
    if not full.is_file():
        raise HTTPException(status_code=404, detail="资源不存在")
    return FileResponse(full, headers={"Cache-Control": "private, no-store"})


def _render(markdown: str, title: str) -> str:
    try:
        result = render_site_body(markdown, title)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not result:
        raise HTTPException(status_code=400, detail="正文不能为空")
    return result


@router.post("", response_model=ArticleOut, status_code=201)
def create_article(
    payload: ArticleCreate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITE_ROLES)),
):
    check_upload_refs(ctx["tenant_id"], payload.body_md, payload.cover_key)
    body_html = _render(payload.body_md, payload.title)
    article = NewsArticle(
        tenant_id=ctx["tenant_id"],
        slug=make_slug(payload.publish_date),
        title=payload.title,
        body_md=payload.body_md,
        body_html=body_html,
        category=payload.category,
        summary=payload.summary or make_summary(body_html),
        cover_key=payload.cover_key,
        source_file=None,
        publish_date=payload.publish_date or datetime.now(),
        layout_key=payload.layout_key,
        sort_weight=payload.sort_weight,
        status=1,
    )
    db.add(article)
    db.commit()
    db.refresh(article)
    return article


@router.get("/{article_id}", response_model=ArticleOut)
def get_article(
    article_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*ALL_ROLES)),
):
    article = db.query(NewsArticle).filter(NewsArticle.id == article_id).first()
    if article is None:
        raise HTTPException(status_code=404, detail="资讯不存在")
    return _one_out(db, article)


@router.put("/{article_id}", response_model=ArticleOut)
def update_article(
    article_id: int,
    payload: ArticleUpdate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITE_ROLES)),
):
    article = db.query(NewsArticle).filter(NewsArticle.id == article_id).first()
    if article is None:
        raise HTTPException(status_code=404, detail="资讯不存在")
    data = payload.model_dump(exclude_unset=True)
    body_md = data.pop("body_md", None)
    check_upload_refs(ctx["tenant_id"], body_md, data.get("cover_key"))
    data.pop("source_file", None)
    if "cover_key" in data and not data["cover_key"]:
        data["cover_key"] = ""  # 区别于旧版导入时缺失的封面
    body_html = _render(body_md, data.get("title") or article.title) if body_md is not None else None
    if body_html and not data.get("summary", article.summary):
        data["summary"] = make_summary(body_html)
    for key, value in data.items():
        if value is not None or key in ("summary", "cover_key", "source_file", "publish_date"):
            setattr(article, key, value)

    # 已上线/已下架/官网来源的资讯：正文写回官网文件，数据库不留副本
    if article.status in (3, 4) or article.source == "site":
        try:
            root = site_root_for_tenant(db, ctx["tenant_id"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        site = _site_for(db, ctx["tenant_id"])
        if body_html is None:
            body_html, _ = read_article_body(article_root(root, article), article.source_file)
            if not body_html:
                raise HTTPException(status_code=400, detail="官网正文读取失败，请检查源文件")
            if not article.summary:
                article.summary = make_summary(body_html)
        item = renderer.article_dict(article)
        item["body_html"] = body_html or ""
        destination = archive_root(article) if article.status == 4 else article_root(root, article)
        write_article_detail(destination, item, renderer.site_brand(site, root))
        article.body_md = ""
        article.body_html = None
        article.source = "site"
        article.source_file = article.source_file or f"news/{article.slug}.html"
    elif body_md is not None:  # 草稿仍只存库，发布时才写成官网文件
        article.body_md = body_md
        article.body_html = body_html
    elif not article.summary:
        article.summary = make_summary(article.body_html or "")

    db.commit()
    db.refresh(article)
    return _one_out(db, article)


@router.delete("/{article_id}", status_code=204)
def delete_article(
    article_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role("owner", "admin")),
):
    article = db.query(NewsArticle).filter(NewsArticle.id == article_id).first()
    if article is None:
        raise HTTPException(status_code=404, detail="资讯不存在")
    if article.status != 1:
        raise HTTPException(status_code=400, detail="已上线资讯请用「下架」，不要删除索引")
    db.delete(article)
    db.commit()


@router.post("/{article_id}/publish", response_model=ArticleOut)
def publish_article(
    article_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITE_ROLES)),
):
    article = db.query(NewsArticle).filter(NewsArticle.id == article_id).first()
    if article is None:
        raise HTTPException(status_code=404, detail="资讯不存在")
    site = _site_for(db, ctx["tenant_id"])
    if site is None or site.status != 1:
        raise HTTPException(status_code=400, detail="请先配置官网信息")

    # 新稿先生成到私有目录，部署时再把完整页面和图片一起写入官网。
    if article.status == 1 and article.source == "manual":
        if not article.body_md:
            raise HTTPException(status_code=400, detail="草稿正文为空，无法生成官网详情页")
        try:
            root = site_root_for_tenant(db, ctx["tenant_id"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not (root / "news").is_dir():
            raise HTTPException(status_code=400, detail="未找到官网 news 目录，请检查官网文件地址")
        item = renderer.article_dict(article)
        item["body_html"] = _render(article.body_md, article.title)
        write_article_detail(archive_root(article), item, renderer.site_brand(site, root))
        article.body_md = ""
        article.body_html = None
        article.source = "site"
        article.source_file = f"news/{article.slug}.html"

    article.status = 2  # 待同步
    db.add(AuditLog(tenant_id=ctx["tenant_id"], actor_id=ctx["user_id"], action="article.publish",
                    detail={"article_id": article_id, "slug": article.slug}, ip=""))
    site_id = site.id
    db.commit()
    # 部署在独立连接提交。此处不要提前查询，否则 MySQL 会固定部署前的读快照。
    task_id = create_deploy_task(ctx["tenant_id"], site_id, run_sync=True)
    db.refresh(article)
    task = db.get(DeployTask, task_id)
    if task and task.status == "failed":
        reason = task.error_msg or "请查看同步记录"
        raise HTTPException(status_code=502, detail=f"资讯已保存，同步失败，可重试：{reason}")
    if not task or task.status != "success" or article.status != 3:
        raise HTTPException(status_code=502, detail=f"资讯已保存，尚未确认同步结果。请先查看同步记录（任务 {task_id}），避免重复发布。")
    return _one_out(db, article).model_copy(update={"sync_message": _sync_message(db, site, "发布")})


def _sync_message(db: Session, site: SiteConfig, action: str) -> str:
    state = describe_site(db, site).deploy_state
    target = {"preview": "工作目录和预览区", "mounted": "官网挂载目录", "ftp": "远程目录"}.get(state, "部署目录")
    return f"已在{target}{action}"


@router.post("/{article_id}/offline", response_model=ArticleOut)
def offline_article(
    article_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITE_ROLES)),
):
    article = db.query(NewsArticle).filter(NewsArticle.id == article_id).first()
    if article is None:
        raise HTTPException(status_code=404, detail="资讯不存在")
    site = _site_for(db, ctx["tenant_id"])
    if article.status not in (3, 4):
        raise HTTPException(status_code=409, detail="仅已上线资讯可以下架")
    if not site or site.status != 1:
        raise HTTPException(status_code=400, detail="请先配置官网信息")
    db.commit()  # 结束校验时的读事务，以下架连接提交后的状态为准。
    try:
        offline_incremental(article_id, ctx["tenant_id"], ctx["user_id"])
    except Exception as exc:
        db.rollback()
        db.add(AuditLog(tenant_id=ctx["tenant_id"], actor_id=ctx["user_id"],
                        action="article.offline.failed",
                        detail={"article_id": article_id, "error": str(exc)[:500]}, ip=""))
        db.commit()
        raise HTTPException(status_code=502, detail=f"下架失败：{exc}") from exc
    db.refresh(article)
    return ArticleOut.model_validate(article).model_copy(update={"sync_message": _sync_message(db, site, "下架")})
