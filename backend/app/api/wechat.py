"""微信公众号白名单配置 + 一键发布到草稿箱。

企业只能看/改自己的公众号与文章，超管可跨租户指定目标平台。
AppSecret 加密入库、绝不回显；发布结果逐篇逐公众号返回。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .media import check_upload_refs
from ..core.deps import is_super_admin, require_scope, require_scope_role
from ..core.security import decrypt_credential, encrypt_credential
from ..database import get_db
from ..models.entities import DraftArticle, Tenant, WechatAccount, WechatPublishLog
from ..schemas.dto import (
    DraftArticleCreate,
    DraftArticleOut,
    DraftArticleUpdate,
    PublishLogOut,
    PublishRequest,
    WechatAccountCreate,
    WechatAccountOut,
    WechatAccountUpdate,
)
from ..services import wechat
from ..storage import get_storage

router = APIRouter(prefix="/api/wechat", tags=["wechat"])

WRITERS = ("owner", "admin", "editor")
DELETERS = ("owner", "admin")
COVER_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp"}
MAX_COVER_BYTES = 10 * 1024 * 1024


def _tenant_name(db: Session, tenant_id: int) -> str | None:
    tenant = db.scalar(
        select(Tenant).execution_options(skip_tenant_filter=True).where(Tenant.id == tenant_id)
    )
    return tenant.name if tenant else None


def _account_out(db: Session, row: WechatAccount) -> WechatAccountOut:
    return WechatAccountOut.model_validate(row).model_copy(update={
        "secret_set": bool(row.app_secret_enc),
        "tenant_name": _tenant_name(db, row.tenant_id),
    })


def _article_out(db: Session, row: DraftArticle) -> DraftArticleOut:
    return DraftArticleOut.model_validate(row).model_copy(update={
        "cover_url": get_storage().url(row.cover_key) if row.cover_key else None,
        "tenant_name": _tenant_name(db, row.tenant_id),
    })


def _log_out(db: Session, row: WechatPublishLog) -> PublishLogOut:
    return PublishLogOut.model_validate(row).model_copy(update={
        "tenant_name": _tenant_name(db, row.tenant_id),
    })


def _get_account(db: Session, account_id: int) -> WechatAccount:
    row = db.scalar(select(WechatAccount).where(WechatAccount.id == account_id))
    if row is None:
        raise HTTPException(status_code=404, detail="公众号配置不存在")
    return row


def _get_article(db: Session, article_id: int) -> DraftArticle:
    row = db.scalar(select(DraftArticle).where(DraftArticle.id == article_id))
    if row is None:
        raise HTTPException(status_code=404, detail="待发布文章不存在")
    return row


# ===== 公众号配置 =====
@router.get("/accounts", response_model=list[WechatAccountOut], summary="公众号白名单列表")
def list_accounts(
    all: bool = Query(default=False, description="超管平台视角：跨全部平台"),
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope),
):
    stmt = select(WechatAccount).where(WechatAccount.deleted_at.is_(None))
    if all:
        if not is_super_admin(ctx):
            raise HTTPException(status_code=403, detail="仅平台管理员可查看全部平台")
        stmt = stmt.execution_options(skip_tenant_filter=True)
        if tenant_id is not None:
            stmt = stmt.where(WechatAccount.tenant_id == tenant_id)
    rows = db.scalars(stmt.order_by(WechatAccount.status.desc(), WechatAccount.id)).all()
    return [_account_out(db, row) for row in rows]


@router.post("/accounts", response_model=WechatAccountOut, status_code=201, summary="添加公众号")
def create_account(
    payload: WechatAccountCreate,
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    name, app_id = payload.name.strip(), payload.app_id.strip()
    duplicate = db.scalar(
        select(WechatAccount).where(
            (WechatAccount.tenant_id == ctx["tenant_id"])
            & ((WechatAccount.name == name) | (WechatAccount.app_id == app_id))
        )
    )
    if duplicate:
        raise HTTPException(status_code=400, detail="公众号名称或 AppID 已存在")
    row = WechatAccount(
        tenant_id=ctx["tenant_id"],
        name=name,
        app_id=app_id,
        app_secret_enc=encrypt_credential(payload.app_secret.strip(), ctx["tenant_id"]),
        remark=payload.remark,
        status=payload.status,
        created_by=ctx["user_id"],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _account_out(db, row)


@router.post("/accounts/{account_id}/check", summary="检查公众号凭证，不提交草稿")
def check_account(
    account_id: int, db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    row = _get_account(db, account_id)
    if row.status != 1:
        raise HTTPException(status_code=400, detail="该公众号已停用")
    try:
        secret = decrypt_credential(row.app_secret_enc, row.tenant_id)
    except Exception:
        raise HTTPException(status_code=500, detail="后端无法解密已保存的 AppSecret。请管理员检查加密配置，或在「编辑」中重新保存密钥。") from None
    try:
        wechat.get_access_token(row.tenant_id, row.id, row.app_id, secret)
    except wechat.WechatConnectionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except wechat.WechatError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        raise HTTPException(status_code=502, detail="后端处理微信凭证时发生异常，请管理员检查服务运行环境。") from None
    return {"valid": True}


@router.put("/accounts/{account_id}", response_model=WechatAccountOut, summary="编辑公众号（密钥留空保留）")
def update_account(
    account_id: int,
    payload: WechatAccountUpdate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    row = _get_account(db, account_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("name"):
        data["name"] = data["name"].strip()
    if data.get("app_id"):
        data["app_id"] = data["app_id"].strip()
    secret = data.pop("app_secret", None)
    if secret and secret.strip():
        data["app_secret_enc"] = encrypt_credential(secret.strip(), row.tenant_id)
    for key, value in data.items():
        if value is not None:
            setattr(row, key, value)
    db.commit()
    db.refresh(row)
    if "app_secret_enc" in data or "app_id" in data:
        wechat.clear_token_cache(row.tenant_id, row.id)
    return _account_out(db, row)


@router.delete("/accounts/{account_id}", summary="删除公众号配置（软删除）")
def delete_account(
    account_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*DELETERS)),
):
    from datetime import datetime

    row = _get_account(db, account_id)
    row.deleted_at = datetime.utcnow()
    wechat.clear_token_cache(row.tenant_id, row.id)
    db.commit()
    return {"message": "已删除", "id": row.id}


# ===== 待发布文章 =====
@router.get("/articles", response_model=list[DraftArticleOut], summary="待发布文章列表")
def list_articles(
    all: bool = Query(default=False, description="超管平台视角：跨全部平台"),
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope),
):
    stmt = select(DraftArticle)
    if all:
        if not is_super_admin(ctx):
            raise HTTPException(status_code=403, detail="仅平台管理员可查看全部平台")
        stmt = stmt.execution_options(skip_tenant_filter=True)
        if tenant_id is not None:
            stmt = stmt.where(DraftArticle.tenant_id == tenant_id)
    rows = db.scalars(stmt.order_by(DraftArticle.id.desc())).all()
    return [_article_out(db, row) for row in rows]


@router.get("/articles/{article_id}", response_model=DraftArticleOut, summary="待发布文章详情")
def get_article(
    article_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope),
):
    return _article_out(db, _get_article(db, article_id))


@router.post("/articles", response_model=DraftArticleOut, status_code=201, summary="新增待发布文章")
def create_article(
    payload: DraftArticleCreate,
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    check_upload_refs(ctx["tenant_id"], payload.content_html, payload.cover_key)
    row = DraftArticle(
        tenant_id=ctx["tenant_id"],
        title=payload.title.strip(),
        author=payload.author,
        digest=payload.digest,
        content_html=payload.content_html,
        cover_key=payload.cover_key,
        status=payload.status,
        created_by=ctx["user_id"],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _article_out(db, row)


@router.put("/articles/{article_id}", response_model=DraftArticleOut, summary="编辑待发布文章")
def update_article(
    article_id: int,
    payload: DraftArticleUpdate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    row = _get_article(db, article_id)
    data = payload.model_dump(exclude_unset=True)
    check_upload_refs(ctx["tenant_id"], data.get("content_html"), data.get("cover_key"))
    if data.get("title"):
        data["title"] = data["title"].strip()
    for key, value in data.items():
        if value is not None:
            setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return _article_out(db, row)


@router.delete("/articles/{article_id}", summary="删除文章（待发布软删除 / 已发布可物理删除）")
def delete_article(
    article_id: int,
    hard: bool = Query(default=False, description="物理删除已发布文章；发布历史保留标题快照"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*DELETERS)),
):
    row = _get_article(db, article_id)
    if hard:
        if row.publish_status == "pending":
            raise HTTPException(status_code=400, detail="待发布文章请用普通删除；物理删除仅用于已发布文章")
        # 历史记录保留，解除文章关联，避免物理删除后留下悬空 article_id
        db.query(WechatPublishLog).filter(
            WechatPublishLog.article_id == article_id,
            WechatPublishLog.tenant_id == ctx["tenant_id"],
        ).update({WechatPublishLog.article_id: None}, synchronize_session=False)
        db.delete(row)
    else:
        row.deleted_at = datetime.utcnow()
    db.commit()
    return {"message": "已物理删除" if hard else "已删除", "id": article_id}


@router.post("/upload-cover", summary="上传封面图片")
async def upload_cover(
    file: UploadFile = File(...),
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(data) > MAX_COVER_BYTES:
        raise HTTPException(status_code=400, detail="封面图片不能超过 10MB")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in COVER_EXTS:
        raise HTTPException(status_code=400, detail="仅支持 jpg / png / gif / bmp 图片")
    key = f"wechat-covers/{ctx['tenant_id']}/{uuid.uuid4().hex}{ext}"
    get_storage().save(key, data)
    return {"key": key, "url": get_storage().url(key)}


# ===== 发布历史 =====
@router.get("/publish-logs", response_model=list[PublishLogOut], summary="公众号发布历史")
def list_publish_logs(
    all: bool = Query(default=False, description="超管平台视角：跨全部平台"),
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    article_id: int | None = Query(default=None, description="只看某篇文章的历史"),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope),
):
    stmt = select(WechatPublishLog)
    if all:
        if not is_super_admin(ctx):
            raise HTTPException(status_code=403, detail="仅平台管理员可查看全部平台")
        stmt = stmt.execution_options(skip_tenant_filter=True)
        if tenant_id is not None:
            stmt = stmt.where(WechatPublishLog.tenant_id == tenant_id)
    if article_id is not None:
        stmt = stmt.where(WechatPublishLog.article_id == article_id)
    rows = db.scalars(
        stmt.order_by(WechatPublishLog.created_at.desc(), WechatPublishLog.id.desc()).limit(limit)
    ).all()
    return [_log_out(db, row) for row in rows]


# ===== 一键发布 =====
@router.post("/publish", summary="一键发布文章到多个公众号草稿箱")
def publish(
    payload: PublishRequest,
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    article_ids = list(dict.fromkeys(payload.article_ids))
    account_ids = list(dict.fromkeys(payload.account_ids))
    articles = list(db.scalars(
        select(DraftArticle).where(
            DraftArticle.id.in_(article_ids),
            DraftArticle.tenant_id == ctx["tenant_id"],
            DraftArticle.status == 1,
        )
    ).all())
    accounts = list(db.scalars(
        select(WechatAccount).where(
            WechatAccount.id.in_(account_ids),
            WechatAccount.tenant_id == ctx["tenant_id"],
            WechatAccount.status == 1,
        )
    ).all())
    if len(articles) != len(article_ids):
        raise HTTPException(status_code=400, detail="部分文章不存在、已停用或不属于当前平台")
    if len(accounts) != len(account_ids):
        raise HTTPException(status_code=400, detail="部分公众号不存在、已停用或不属于当前平台")

    results: list[dict] = []
    for account in accounts:
        results.extend(wechat.publish_to_account(account, articles))

    # 逐篇更新发布状态，并追加发布历史（文章物理删除后仍可查）
    now = datetime.utcnow()
    by_article: dict[int, list[dict]] = {article.id: [] for article in articles}
    for item in results:
        by_article.setdefault(item["article_id"], []).append(item)
        db.add(WechatPublishLog(
            tenant_id=ctx["tenant_id"],
            article_id=item["article_id"],
            article_title=item["article_title"],
            account_id=item["account_id"],
            account_name=item["account_name"],
            success=1 if item["success"] else 0,
            error=item["error"],
            draft_media_id=item["draft_media_id"] or None,
            created_by=ctx["user_id"],
            created_at=now,
        ))
    for article in articles:
        items = by_article.get(article.id, [])
        succeeded_items = [item for item in items if item["success"]]
        if succeeded_items:
            article.publish_status = "published" if len(succeeded_items) == len(items) else "partial"
            article.published_at = now
            article.publish_count += len(succeeded_items)
        elif items:
            article.publish_status = "failed"
    db.commit()

    succeeded = sum(1 for r in results if r["success"])
    return {
        "total": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "article_count": len(articles),
        "account_count": len(accounts),
        "results": results,
    }
