"""官网文件浏览与编辑 API（默认仅超管，客户管理员需审批授权）。"""
from __future__ import annotations

import mimetypes

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.deps import (
    is_super_admin, require_file_access, require_file_scope, require_role, require_tenant,
)
from ..database import get_db
from ..models.entities import FileAccessRequest, Tenant, TenantMember
from ..schemas.dto import FileAccessApply, FileAccessStatusOut
from ..services.file_manager import PREVIEW_SUFFIXES, TEXT_SUFFIXES, get_manager

router = APIRouter(prefix="/api/files", tags=["files"])


def _latest_request(db: Session, tenant_id: int, user_id: int) -> FileAccessRequest | None:
    return db.scalar(
        select(FileAccessRequest)
        .where(FileAccessRequest.tenant_id == tenant_id, FileAccessRequest.user_id == user_id)
        .order_by(FileAccessRequest.id.desc())
    )


@router.get("/access", response_model=FileAccessStatusOut, summary="文件管理权限状态")
def access_status(
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_tenant),
):
    super_admin = is_super_admin({"platform_role": ctx["platform_role"]})
    member = None
    if not super_admin:
        member = db.scalar(
            select(TenantMember).where(
                TenantMember.tenant_id == ctx["tenant_id"],
                TenantMember.user_id == ctx["user_id"],
            )
        )
    granted = bool(member and member.file_access)
    role = ctx["role"]
    latest = None if super_admin else _latest_request(db, ctx["tenant_id"], ctx["user_id"])
    return FileAccessStatusOut(
        super_admin=super_admin,
        allowed=super_admin or (granted and role in ("owner", "admin")),
        granted=granted,
        role=role,
        can_apply=(
            not super_admin and role in ("owner", "admin") and not granted
            and (latest is None or latest.status != "pending")
        ),
        request={
            "id": latest.id,
            "status": latest.status,
            "reason": latest.reason,
            "review_note": latest.review_note,
            "created_at": latest.created_at,
            "reviewed_at": latest.reviewed_at,
        } if latest else None,
    )


@router.post("/access/apply", summary="客户管理员申请文件管理权限")
def apply_access(
    payload: FileAccessApply,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin")),
):
    if is_super_admin({"platform_role": ctx["platform_role"]}):
        raise HTTPException(status_code=400, detail="超管无需申请，默认拥有文件管理权限")
    reason = (payload.reason or "").strip()
    if len(reason) < 5:
        raise HTTPException(status_code=400, detail="请填写申请理由（至少 5 个字）")
    member = db.scalar(
        select(TenantMember).where(
            TenantMember.tenant_id == ctx["tenant_id"],
            TenantMember.user_id == ctx["user_id"],
        )
    )
    if member is not None and member.file_access:
        raise HTTPException(status_code=400, detail="已获授权，无需重复申请")
    latest = _latest_request(db, ctx["tenant_id"], ctx["user_id"])
    if latest is not None and latest.status == "pending":
        raise HTTPException(status_code=400, detail="已有待审批申请，请等待超管处理")
    req = FileAccessRequest(
        tenant_id=ctx["tenant_id"], user_id=ctx["user_id"],
        reason=reason, status="pending",
    )
    db.add(req)
    db.commit()
    return {"message": "申请已提交，请等待平台超管审批", "id": req.id, "status": "pending"}


@router.get("", summary="列出目录文件（超管可指定租户）")
def list_files(
    path: str = "",
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_file_scope),
):
    try:
        manager = get_manager(ctx["tenant_id"], db)
        tenant = db.scalar(select(Tenant).where(Tenant.id == ctx["tenant_id"]))
        return {
            "driver": "local" if "Local" in type(manager).__name__ else "ftp",
            "root_label": getattr(manager, "root_label", "站点根目录"),
            "tenant_id": ctx["tenant_id"],
            "tenant_name": tenant.name if tenant else "",
            "path": path,
            "items": manager.list(path),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/preview", summary="预览图片文件")
def preview_file(
    path: str,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_file_scope),
):
    if not path.lower().endswith(tuple(PREVIEW_SUFFIXES)):
        raise HTTPException(status_code=400, detail="仅支持图片预览")
    try:
        manager = get_manager(ctx["tenant_id"], db)
        data = manager.read_bytes(path)
        media, _ = mimetypes.guess_type(path)
        return Response(content=data, media_type=media or "application/octet-stream")
    except (ValueError, OSError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/read", summary="读取文本文件内容")
def read_file(
    path: str,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_file_scope),
):
    if not path.lower().endswith(tuple(TEXT_SUFFIXES)):
        raise HTTPException(status_code=400, detail="仅支持文本类文件在线查看")
    try:
        manager = get_manager(ctx["tenant_id"], db)
        return {"path": path, "content": manager.read(path)}
    except (ValueError, OSError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"读取失败: {e}")


@router.put("/write", summary="保存文本内容")
def write_file(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_file_scope),
):
    path = payload.get("path", "")
    content = payload.get("content", "")
    if not path.lower().endswith(tuple(TEXT_SUFFIXES)):
        raise HTTPException(status_code=400, detail="仅支持文本类文件在线编辑")
    try:
        manager = get_manager(ctx["tenant_id"], db)
        manager.write(path, content)
        return {"message": "文件已保存", "path": path}
    except (ValueError, OSError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"保存失败: {e}")
