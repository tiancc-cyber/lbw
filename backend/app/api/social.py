"""多平台账号配置与图文发布（按当前租户隔离）。

账号 cookie 以 AES-256-GCM 加密入库，接口只返回是否已配置；发布时临时落盘给 sau CLI，
命令结束后立刻回读加密并删除明文。每个账号带 platform 字段（见 social_upload.PLATFORMS），
单图文使用 /publish，文章和视频由分发模块投递。
"""
from __future__ import annotations

import uuid
import re
from datetime import datetime
from pathlib import Path

from fastapi import Request, Response, APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.deps import is_super_admin, require_scope, require_scope_role
from ..core.security import encrypt_credential
from ..database import get_db
from ..models.entities import SocialAccount, SocialPublishLog, Tenant
from ..schemas.dto import (
    SocialAccountCreate,
    SocialAccountOut,
    SocialAccountUpdate,
    SocialPublishLogOut,
    SocialPublishRequest,
)
from ..services import social_upload, verification
from ..storage import get_storage

router = APIRouter(prefix="/api/social", tags=["social"])

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024


require_social_scope = require_scope_role("owner", "admin", "editor")


def _check_all(all_tenants: bool, ctx: dict) -> None:
    if all_tenants and not is_super_admin(ctx):
        raise HTTPException(status_code=403, detail="仅平台管理员可查看全部租户")


def _tenant_name(db: Session, tenant_id: int) -> str | None:
    tenant = db.scalar(
        select(Tenant).execution_options(skip_tenant_filter=True).where(Tenant.id == tenant_id)
    )
    return tenant.name if tenant else None


def _account_out(db: Session, row: SocialAccount) -> SocialAccountOut:
    return SocialAccountOut.model_validate(row).model_copy(update={
        "cookie_set": bool(row.cookie_enc),
        "login_notice": verification.login_notice(row),
        "tenant_name": _tenant_name(db, row.tenant_id),
    })


def _log_out(db: Session, row: SocialPublishLog) -> SocialPublishLogOut:
    return SocialPublishLogOut.model_validate(row).model_copy(update={
        "tenant_name": _tenant_name(db, row.tenant_id),
    })


def _get_account(db: Session, account_id: int) -> SocialAccount:
    row = db.scalar(select(SocialAccount).where(SocialAccount.id == account_id))
    if row is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    return row


def _validated_cookie(text: str, platform: str) -> str:
    try:
        return social_upload.validate_cookie_json(text, platform)
    except social_upload.SocialUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _save_cookie(row: SocialAccount, text: str | None) -> None:
    if text:
        row.cookie_enc = encrypt_credential(_validated_cookie(text, row.platform), row.tenant_id)


# ===== 账号管理 =====
@router.get("/accounts", response_model=list[SocialAccountOut], summary="平台账号列表")
def list_accounts(
    all: bool = Query(default=False, description="仅超管可查询全部租户"),
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    platform: str | None = Query(default=None, description="按平台过滤"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope),
):
    _check_all(all, ctx)
    stmt = select(SocialAccount).where(SocialAccount.deleted_at.is_(None))
    if all:
        stmt = stmt.execution_options(skip_tenant_filter=True)
        if tenant_id is not None:
            stmt = stmt.where(SocialAccount.tenant_id == tenant_id)
    if platform:
        stmt = stmt.where(SocialAccount.platform == platform)
    rows = db.scalars(stmt.order_by(SocialAccount.id.desc())).all()
    return [_account_out(db, row) for row in rows]


@router.post("/accounts", response_model=SocialAccountOut, status_code=201, summary="添加平台账号（上传 cookie 或扫码）")
def create_account(
    payload: SocialAccountCreate,
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_social_scope),
):
    platform = payload.platform or "douyin"
    try:
        social_upload.platform_meta(platform)
    except social_upload.SocialUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    cookie_json = payload.cookie_json.strip()
    if cookie_json:
        cookie_json = _validated_cookie(cookie_json, platform)
    # 账号标识由服务端生成，用户不再填写；极小概率撞号时重试几次。
    for _ in range(5):
        local_key = social_upload.generate_local_key(platform)
        account_key = social_upload.build_account_key(ctx["tenant_id"], local_key)
        duplicate = db.scalar(
            select(SocialAccount).where(
                SocialAccount.tenant_id == ctx["tenant_id"],
                SocialAccount.platform == platform,
                SocialAccount.account_key == account_key,
            )
        )
        if not duplicate:
            break
    else:
        raise HTTPException(status_code=500, detail="生成账号标识失败，请重试")
    row = SocialAccount(
        tenant_id=ctx["tenant_id"],
        platform=platform,
        name=payload.name.strip(),
        account_key=account_key,
        cookie_enc=encrypt_credential(cookie_json, ctx["tenant_id"]) if cookie_json else None,
        status=payload.status,
        remark=payload.remark,
        # 平台专属扩展字段（如雪球/大鱼号的期望昵称），按平台白名单过滤
        extra_json=social_upload.normalize_account_extra(platform, payload.extra),
        created_by=ctx["user_id"],
        last_login_at=datetime.utcnow() if cookie_json else None,
        cookie_status="unknown",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    social_upload.clear_cookie_file(account_key, platform)
    return _account_out(db, row)


@router.put("/accounts/{account_id}", response_model=SocialAccountOut, summary="编辑抖音账号")
def update_account(
    account_id: int,
    payload: SocialAccountUpdate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_social_scope),
):
    row = _get_account(db, account_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("name"):
        data["name"] = data["name"].strip()
    cookie_json = data.pop("cookie_json", None)
    extra = data.pop("extra", None)
    if cookie_json and cookie_json.strip():
        _save_cookie(row, cookie_json.strip())
        row.cookie_status = "unknown"
        row.last_login_at = datetime.utcnow()
    for key, value in data.items():
        if value is not None:
            setattr(row, key, value)
    if extra is not None:
        row.extra_json = social_upload.normalize_account_extra(row.platform, extra)
    db.commit()
    db.refresh(row)
    return _account_out(db, row)


@router.post("/accounts/{account_id}/login", summary="发起或刷新扫码登录")
def start_login(
    account_id: int,
    force: bool = Query(default=False, description="true=终止旧会话并重新生成二维码"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_social_scope),
):
    row = _get_account(db, account_id)
    if row.status != 1:
        raise HTTPException(status_code=400, detail="账号已停用")
    if row.platform == "bilibili":
        raise HTTPException(status_code=400, detail="哔哩哔哩需要本机终端登录，暂不支持网页登录")
    try:
        session = social_upload.start_login(row, force=force)
    except social_upload.SocialUploadError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "status": session.get("status"),
        "message": "已重新生成二维码，请等待页面更新" if force
        else ("已启动扫码登录，请轮询 login-status 获取二维码" if session.get("status") == "running" else "扫码登录正在进行中"),
    }


@router.get("/accounts/{account_id}/login-status", summary="查询扫码登录状态与二维码")
def login_status(
    account_id: int,
    response: Response,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_social_scope),
):
    row = _get_account(db, account_id)
    response.headers["Cache-Control"] = "private, no-store"
    return social_upload.login_status(account_id, row.account_key, row.platform)


@router.delete("/accounts/{account_id}", summary="删除平台账号（软删除）")
def delete_account(
    account_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role("owner", "admin")),
):
    row = _get_account(db, account_id)
    row.deleted_at = datetime.utcnow()
    social_upload.clear_cookie_file(row.account_key, row.platform)
    db.commit()
    return {"message": "已删除", "id": row.id}


@router.post("/accounts/{account_id}/check", summary="检查抖音 cookie 是否仍有效")
def check_account(
    account_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_social_scope),
):
    row = _get_account(db, account_id)
    try:
        result = social_upload.check_account(row)
    except social_upload.SocialUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _save_cookie(row, result.get("cookie_text"))
    if result["success"]:
        row.cookie_status = "valid" if result["valid"] else "invalid"
        row.last_check_at = datetime.utcnow()
    db.commit()
    return {"valid": result["valid"], "error": result["error"]}


@router.post("/upload-video", summary="上传多平台分发视频")
async def upload_video(file: UploadFile = File(...), ctx: dict = Depends(require_social_scope)):
    from ..services.distribution_media import MAX_VIDEO_BYTES
    if Path(file.filename or "").suffix.lower() != ".mp4":
        raise HTTPException(status_code=400, detail="请选择 MP4 视频")
    data = await file.read(MAX_VIDEO_BYTES + 1)
    if len(data) > MAX_VIDEO_BYTES or data[4:8] != b"ftyp":
        raise HTTPException(status_code=400, detail="请选择 100 MB 以内的有效 MP4 文件")
    key = f"social-videos/{ctx['tenant_id']}/{uuid.uuid4().hex}.mp4"
    get_storage().save(key, data)
    return {"key": key, "url": get_storage().url(key)}


# ===== 图片与发布 =====
@router.post("/upload-image", summary="上传抖音图文图片")
async def upload_image(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_social_scope),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="单张图片不能超过 10MB")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="仅支持 jpg / jpeg / png / webp / bmp 图片")
    key = f"douyin-images/{ctx['tenant_id']}/{uuid.uuid4().hex}{ext}"
    get_storage().save(key, data)
    return {"key": key, "url": get_storage().url(key)}


@router.post("/publish", summary="发布一条抖音图文")
def publish_note(
    payload: SocialPublishRequest,
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_social_scope),
):
    account = _get_account(db, payload.account_id)
    label = social_upload.platform_meta(account.platform)["label"]
    if any(not re.fullmatch(rf"douyin-images/{ctx['tenant_id']}/[a-f0-9]{{32}}[.](?:png|jpe?g|bmp|webp)", k)
           for k in payload.image_keys):
        raise HTTPException(status_code=400, detail="图片不属于当前平台，请重新上传")
    if len(",".join(payload.tags)) > 200:
        raise HTTPException(status_code=400, detail="话题总长度不能超过 200 字")
    if account.status != 1:
        raise HTTPException(status_code=400, detail=f"该{label}账号已停用")
    if not account.cookie_enc:
        raise HTTPException(status_code=400, detail=f"该{label}账号尚未配置登录态 cookie，请先扫码登录")
    try:
        publish_at = social_upload.normalize_publish_at(payload.publish_at)
    except social_upload.SocialUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        with verification.delivery(ctx, None, payload.title, account):
            result = social_upload.publish_note(
                account, payload.title, payload.note, payload.image_keys, payload.tags,
                publish_at=publish_at,
            )
    except social_upload.SocialUploadError as exc:
        result = {"success": False, "error": str(exc), "cookie_text": None}

    _save_cookie(account, result.get("cookie_text"))
    if result["success"]:
        account.cookie_status = "valid"
    elif "cookie" in (result.get("error") or "").lower():
        account.cookie_status = "invalid"

    db.add(SocialPublishLog(
        platform=account.platform,
        tenant_id=ctx["tenant_id"],
        account_id=account.id,
        account_name=account.name,
        title=payload.title,
        note=payload.note or None,
        image_count=len(payload.image_keys),
        tags=",".join(payload.tags) or None,
        success=1 if result["success"] else 0,
        error=result.get("error"),
        created_by=ctx["user_id"],
    ))
    db.commit()
    return {
        "success": result["success"],
        "error": result.get("error"),
        "account_id": account.id,
        "account_name": account.name,
        "publish_at": publish_at,
    }


# ===== 发布历史 =====
@router.get("/publish-logs", response_model=list[SocialPublishLogOut], summary="抖音图文发布历史")
def list_publish_logs(
    all: bool = Query(default=False, description="仅超管可查询全部租户"),
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    platform: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope),
):
    _check_all(all, ctx)
    stmt = select(SocialPublishLog).where(SocialPublishLog.deleted_at.is_(None))
    if all:
        stmt = stmt.execution_options(skip_tenant_filter=True)
        if tenant_id is not None:
            stmt = stmt.where(SocialPublishLog.tenant_id == tenant_id)
    if platform:
        stmt = stmt.where(SocialPublishLog.platform == platform)
    rows = db.scalars(
        stmt.order_by(SocialPublishLog.created_at.desc(), SocialPublishLog.id.desc()).limit(limit)
    ).all()
    return [_log_out(db, row) for row in rows]

@router.get("/attention", summary="当前操作员的发布验证与账号提醒")
def attention(
    response: Response,
    all: bool = Query(default=False),
    notices: bool = Query(default=True),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_social_scope),
):
    response.headers["Cache-Control"] = "private, no-store"
    _check_all(all, ctx)
    prompts = verification.list_pending(ctx, all)
    result = {"prompts": prompts}
    if notices:
        result["notices"] = []
        stmt = select(SocialAccount).where(
            SocialAccount.deleted_at.is_(None), SocialAccount.status == 1,
        )
        if all:
            stmt = stmt.execution_options(skip_tenant_filter=True)
        for account in db.scalars(stmt):
            msg = verification.login_notice(account)
            if msg:
                result["notices"].append(dict(
                    tenant_id=account.tenant_id, account_id=account.id, account_name=account.name,
                    platform=account.platform, message=msg,
                ))
    ids = {r["tenant_id"] for r in prompts + result.get("notices", [])}
    names = dict(db.execute(select(Tenant.id, Tenant.name).where(Tenant.id.in_(ids))).all()) if ids else {}
    for row in prompts + result.get("notices", []):
        row["tenant_name"] = names.get(row["tenant_id"])
        row["label"] = social_upload.platform_meta(row["platform"])["label"]
    return result


@router.get("/verification/{key}/qr", summary="查看当前任务的视频号实名验证")
def verification_qr(key: str, ctx: dict = Depends(require_social_scope)):
    import base64
    data = verification.qr_image(ctx, key)
    if not data:
        raise HTTPException(404, "验证已结束或已更新")
    return Response(content=base64.b64decode(data, validate=True), media_type="image/png",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/verification/{key}/{action}", summary="操作当前任务的人工验证")
async def respond(key: str, action: str, request: Request, ctx: dict = Depends(require_social_scope)):
    # 不让字段校验错误把输入值回显到响应或访问日志。
    code = ""
    if action == "submit":
        if request.headers.get("content-type", "").split(";")[0] != "text/plain":
            raise HTTPException(400, "无效的验证请求")
        data = await request.body()
        if not re.fullmatch(rb"[0-9]{4,8}", data):
            raise HTTPException(400, "请输入 4 至 8 位数字验证码")
        code = data.decode("ascii")
    try:
        verification.respond(ctx, key, action, code)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
