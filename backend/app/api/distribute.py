"""一键分发：内容表格 + 后选平台 + 批量发布。

内容先上传保存到 distribute_items，每条各自 targets（可多选、可后改）；
一键发布把所有「已选平台」的内容按各自目标投递，未选平台的跳过。
目标账号、素材与分发记录均限定在当前租户。
"""
from __future__ import annotations

from fastapi import BackgroundTasks, Response, APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .media import check_upload_refs
from ..core.deps import require_scope_role
from ..database import get_db
from ..models.entities import DistributeItem, SocialAccount, WechatAccount
from ..services import social_upload, distribution_media, verification
from ..storage import get_storage
from ..schemas.dto import (
    DistributePreviewIn,
    DistributeItemCreate,
    DistributeItemOut,
    DistributeItemUpdate,
    DistributeOut,
    DistributeRequest,
    DistributeRunOut,
    DistributeTargetIn,
)
from ..services.distribute import distribute as do_distribute
from ..services.distribute import distribute_items as do_distribute_items
from ..services.distribute import deliver_batch, pending_targets, render_content, validate_for_targets

WRITERS = ("owner", "admin", "editor")

router = APIRouter(prefix="/api/distribute", tags=["distribute"])


@router.post("/preview", response_model=dict, summary="预览正文渲染后的 HTML")
def preview_body(
    payload: DistributePreviewIn,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS, "viewer")),
):
    check_upload_refs(ctx["tenant_id"], payload.body_html)
    body = render_content(payload.body_html, payload.body_format)
    doc = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "body{margin:20px;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;"
        "line-height:1.8;color:#333}img{max-width:100%;height:auto}"
        "table{border-collapse:collapse}td,th{border:1px solid #ddd;padding:6px}"
        "</style></head><body>" + body + "</body></html>"
    )
    return {"html": doc}


def _with_image_urls(item: DistributeItem) -> dict:
    data = {
        "id": item.id, "tenant_id": item.tenant_id, "title": item.title,
        "body_html": item.body_html, "body_format": item.body_format or "md", "digest": item.digest,
        "cover_key": item.cover_key,
        "cover_url": get_storage().url(item.cover_key) if item.cover_key else None,
        "image_keys": item.image_keys or [],
        "image_urls": [get_storage().url(k) for k in (item.image_keys or [])],
        "tags": item.tags or [], "targets": item.targets or [],
        "status": item.status, "last_result": item.last_result,
        "created_by": item.created_by,
        "created_at": item.created_at, "updated_at": item.updated_at,
    }
    return data


def _validate_targets(targets: list[DistributeTargetIn]) -> list[dict]:
    data: list[dict] = []
    for t in targets:
        # 平台合法性：wechat + social_upload.PLATFORMS 全集（wechat 走公众号链路，不在社交平台表）
        if t.platform != "wechat":
            try:
                social_upload.platform_meta(t.platform)
            except social_upload.SocialUploadError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if t.account_id < 1 or any(v["platform"] == t.platform and v["account_id"] == t.account_id for v in data):
            raise HTTPException(status_code=400, detail="目标账号无效或重复")
        if t.platform == "wechat" and t.publish_at:
            raise HTTPException(status_code=400, detail="公众号仅支持提交草稿")
        row = t.model_dump(exclude_none=True)
        data.append(row)
    return data


def _check_accounts(db: Session, ctx: dict, targets: list[dict]) -> None:
    """保存和投递前均核验平台与归属，避免将其他租户的账号写进草稿。"""
    expected = {(t["platform"], t["account_id"]) for t in targets}
    if not expected:
        return
    wx = {aid for platform, aid in expected if platform == "wechat"}
    social = {aid for platform, aid in expected if platform != "wechat"}
    found = set()
    if wx:
        found.update(("wechat", aid) for aid in db.scalars(select(WechatAccount.id).where(
            WechatAccount.tenant_id == ctx["tenant_id"], WechatAccount.id.in_(wx),
            WechatAccount.deleted_at.is_(None))))
    if social:
        found.update(db.execute(select(SocialAccount.platform, SocialAccount.id).where(
            SocialAccount.tenant_id == ctx["tenant_id"], SocialAccount.id.in_(social),
            SocialAccount.deleted_at.is_(None))))
    if expected != found:
        raise HTTPException(status_code=400, detail="目标账号不存在或不可用，请重新选择当前租户的账号")


def _validate_content(ctx, title, body, keys, cover, tags, targets):
    import re
    check_upload_refs(ctx["tenant_id"], body)
    if not body.strip():
        raise ValueError("请填写正文")
    for key in [*keys, *([cover] if cover else [])]:
        if not re.fullmatch(rf"(?:douyin-images|wechat-covers)/{ctx['tenant_id']}/[a-f0-9]{{32}}[.](?:png|jpe?g|webp|bmp|gif)", key):
            raise ValueError("素材不属于当前平台或路径无效，请重新上传")
    validate_for_targets(title, keys, tags, targets)
    for t in targets:
        if t.get("mode") or t.get("platform") == "toutiao":
            distribution_media.validate_media(t, ctx["tenant_id"], title, keys)


def _validate_publish_at(value: str | None) -> str | None:
    """兼容旧的单内容入口：定时时间非法时返回 400。"""
    if not value:
        return None
    try:
        return social_upload.normalize_publish_at(value)
    except social_upload.SocialUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/items", response_model=list[DistributeItemOut], summary="分发内容列表")
def list_items(
    tenant_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS, "viewer")),
):
    rows = [_with_image_urls(i) for i in db.scalars(
        select(DistributeItem).order_by(DistributeItem.id.desc())
    ).all()]
    # 等待验证是分发中的临时状态，库中继续保留 running 互斥锁。
    waiting = {p["item_id"] for p in verification.list_pending(ctx)}
    for row in rows:
        if row["status"] == "running" and row["id"] in waiting:
            row["status"] = "waiting"
    return rows


@router.post("/items", response_model=DistributeItemOut, status_code=201, summary="新增分发内容")
def create_item(
    payload: DistributeItemCreate,
    tenant_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    targets = _validate_targets(payload.targets)
    _check_accounts(db, ctx, targets)
    try:
        _validate_content(ctx, payload.title.strip(), payload.body_html, payload.image_keys, payload.cover_key, payload.tags, targets)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    item = DistributeItem(
        tenant_id=ctx["tenant_id"],
        title=payload.title.strip(),
        body_html=payload.body_html,
        body_format=payload.body_format,
        digest=payload.digest,
        cover_key=payload.cover_key,
        image_keys=payload.image_keys,
        tags=payload.tags,
        targets=targets,
        status="draft",
        created_by=ctx["user_id"],
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return _with_image_urls(item)


@router.patch("/items/{item_id}", response_model=DistributeItemOut, summary="修改分发内容（含后选平台）")
def update_item(
    item_id: int,
    payload: DistributeItemUpdate,
    tenant_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    item = db.get(DistributeItem, item_id)
    if item is None or item.tenant_id != ctx["tenant_id"]:
        raise HTTPException(status_code=404, detail="内容不存在")
    if item.status == "running":
        raise HTTPException(status_code=409, detail="正在分发，暂时不能编辑")
    data = payload.model_dump(exclude_unset=True)
    if any(v is None and k not in ("cover_key", "digest") for k, v in data.items()):
        raise HTTPException(status_code=400, detail="内容字段不能为空")
    if "targets" in data and data["targets"] is not None:
        data["targets"] = _validate_targets(
            [DistributeTargetIn(**t) for t in data["targets"]]
        )
    _check_accounts(db, ctx, data.get("targets", item.targets) or [])
    if "title" in data and data["title"]:
        data["title"] = data["title"].strip()
    if any(getattr(item, k) != v for k, v in data.items()):
        item.status, item.last_result = "draft", None
    for key, value in data.items():
        setattr(item, key, value)
    try:
        _validate_content(ctx, item.title, item.body_html, item.image_keys or [], item.cover_key, item.tags or [], item.targets or [])
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    db.refresh(item)
    return _with_image_urls(item)


@router.delete("/items/{item_id}", status_code=204, summary="删除分发内容（软删除）")
def delete_item(
    item_id: int,
    tenant_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    from datetime import datetime
    item = db.get(DistributeItem, item_id)
    if item is None or item.tenant_id != ctx["tenant_id"]:
        raise HTTPException(status_code=404, detail="内容不存在")
    if item.status == "running":
        raise HTTPException(status_code=409, detail="正在分发，暂时不能删除")
    item.deleted_at = datetime.utcnow()
    db.commit()


@router.post("/run", response_model=DistributeRunOut, summary="一键发布所有已选平台的内容")
def run_items(
    item_ids: list[int],
    tasks: BackgroundTasks,
    response: Response,
    background: bool = Query(default=False),
    tenant_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    if not item_ids:
        raise HTTPException(status_code=400, detail="请至少选择一条内容")
    items = list(db.scalars(
        select(DistributeItem).where(DistributeItem.id.in_(item_ids))
    ).all())
    if len(items) != len(set(item_ids)):
        raise HTTPException(status_code=400, detail="部分内容不存在")
    for item in items:
        if item.tenant_id != ctx["tenant_id"]:
            raise HTTPException(status_code=403, detail="无权发布其他平台的内容")
    for item in items:
        _check_accounts(db, ctx, pending_targets(item))
        try:
            # 已经提交的定时目标可能已过期，不应阻塞未成功的其他目标。
            _validate_content(ctx, item.title, item.body_html, item.image_keys or [], item.cover_key,
                              item.tags or [], pending_targets(item))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"「{item.title}」{exc}") from exc
    ids = []
    for item in items:
        if not item.targets:
            continue
        claim = db.execute(update(DistributeItem).where(
            DistributeItem.id == item.id, DistributeItem.tenant_id == ctx["tenant_id"],
            DistributeItem.deleted_at.is_(None), DistributeItem.updated_at == item.updated_at,
            DistributeItem.status.in_(["draft", "failed", "partial"]),
        ).values(status="running", last_result=[r for r in (item.last_result or []) if r.get("success")]))
        if not claim.rowcount:
            db.rollback()
            raise HTTPException(status_code=409, detail="内容已变更、正在分发或已全部提交，请刷新列表")
        ids.append(item.id)
    if background and ids:
        db.commit()
        response.status_code = 202
        tasks.add_task(deliver_batch, ctx, ids)
        return {"total": 0, "succeeded": 0, "skipped": len(items)-len(ids), "results": []}
    return do_distribute_items(db, ctx, items)


@router.post("", response_model=DistributeOut, summary="[兼容] 单内容一键分发到多平台多账号")
def run_distribute(
    payload: DistributeRequest,
    tenant_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role(*WRITERS)),
):
    _check_accounts(db, ctx, [{"platform": platform, "account_id": aid}
                            for platform, ids in (("wechat", payload.wechat_account_ids),
                                                  ("douyin", payload.douyin_account_ids)) for aid in ids])
    if not payload.wechat_account_ids and not payload.douyin_account_ids:
        raise HTTPException(status_code=400, detail="请至少选择一个平台的账号")
    if payload.douyin_account_ids and not payload.image_keys:
        raise HTTPException(status_code=400, detail="抖音图文至少需要一张图片")
    publish_at = _validate_publish_at(payload.douyin_publish_at)
    try:
        targets = [{"platform": p} for p, ids in (
            ("wechat", payload.wechat_account_ids), ("douyin", payload.douyin_account_ids)
        ) if ids]
        _validate_content(ctx, payload.title.strip(), payload.body_html, payload.image_keys, None, payload.tags, targets)
        return do_distribute(
            db, ctx,
            title=payload.title.strip(),
            body_html=payload.body_html,
            digest=payload.digest,
            image_keys=payload.image_keys,
            tags=payload.tags,
            wechat_account_ids=list(dict.fromkeys(payload.wechat_account_ids)),
            douyin_account_ids=list(dict.fromkeys(payload.douyin_account_ids)),
            douyin_publish_at=publish_at,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
