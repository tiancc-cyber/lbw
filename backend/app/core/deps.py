"""认证、租户上下文与 RBAC 依赖。

平台管理员（super_admin）可访问任意租户，租户成员只能访问自己所属的租户。
"""
from __future__ import annotations

from typing import Generator

from fastapi import Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models.entities import Tenant, TenantMember, User
from .security import decode_access_token

SUPER_ADMIN = "super_admin"


def get_current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="缺少认证令牌")
    try:
        payload = decode_access_token(authorization.split(" ", 1)[1].strip())
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="令牌无效或已过期")
    user = db.get(User, int(payload["sub"]))
    if not user or user.status != 1 or user.deleted_at or user.platform_role != payload.get("role", "user"):
        raise HTTPException(status_code=401, detail="账号或权限已变更，请重新登录")
    return {
        "id": user.id,
        "tenant_ids": [int(t) for t in payload.get("tenants", [])],
        "platform_role": payload.get("role", "user"),
    }


def is_super_admin(user: dict) -> bool:
    return user.get("platform_role") == SUPER_ADMIN


def require_platform_admin(user: dict = Depends(get_current_user)) -> dict:
    if not is_super_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅平台管理员可操作")
    return user


def require_tenant(
    x_tenant_id: int | None = Header(default=None),
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Generator[dict, None, None]:
    tenant_id = x_tenant_id or (user["tenant_ids"][0] if user["tenant_ids"] else None)
    if tenant_id is None or tenant_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="未指定租户")

    if is_super_admin(user):
        role = "owner"
    else:
        if tenant_id not in user["tenant_ids"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问该租户")
        member = (
            db.query(TenantMember)
            .join(Tenant, Tenant.id == TenantMember.tenant_id)
            .filter(TenantMember.tenant_id == tenant_id, TenantMember.user_id == user["id"],
                    TenantMember.deleted_at.is_(None), Tenant.deleted_at.is_(None), Tenant.status == 1)
            .first()
        )
        if member is None or member.role not in ("owner", "admin", "editor", "viewer"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="不是该租户成员")
        role = member.role

    db.info["tenant_id"] = tenant_id
    yield {"user_id": user["id"], "tenant_id": tenant_id, "role": role, "platform_role": user["platform_role"]}


def resolve_scope(tenant_id: int | None, ctx: dict, db: Session) -> dict:
    """超管可显式指定目标租户；普通用户只能操作自己所属的租户。"""
    if tenant_id is None or tenant_id == ctx["tenant_id"]:
        return ctx
    if not is_super_admin(ctx):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅平台管理员可跨租户操作")
    if tenant_id <= 0 or db.get(Tenant, tenant_id) is None:
        raise HTTPException(status_code=404, detail="租户不存在")
    db.info["tenant_id"] = tenant_id  # 让全局租户过滤切到目标租户
    return {**ctx, "tenant_id": tenant_id, "scoped": True}


def require_scope(
    tenant_id: int | None = Query(default=None, description="超管可指定目标租户"),
    ctx: dict = Depends(require_tenant),
    db: Session = Depends(get_db),
) -> dict:
    return resolve_scope(tenant_id, ctx, db)


def require_role(*allowed: str):
    def dependency(ctx: dict = Depends(require_tenant)) -> dict:
        if ctx["role"] not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="权限不足")
        return ctx

    return dependency

def require_scope_role(*allowed: str):
    """在可跨租户的上下文上再做角色判断。"""

    def dependency(ctx: dict = Depends(require_scope)) -> dict:
        if ctx["role"] not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="权限不足")
        return ctx

    return dependency


def get_db_for_tenant(ctx: dict = Depends(require_tenant), db: Session = Depends(get_db)) -> Session:
    """给不需要角色判断的接口复用 tenant 上下文。"""
    return db


def require_file_access(
    ctx: dict = Depends(require_tenant),
    db: Session = Depends(get_db),
) -> dict:
    """文件管理权限：超管直通，客户成员必须经超管审批授权。"""
    if is_super_admin({"platform_role": ctx["platform_role"]}):
        return ctx
    if ctx["role"] not in ("owner", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅客户管理员可申请文件管理权限")
    member = db.scalar(
        select(TenantMember).where(
            TenantMember.tenant_id == ctx["tenant_id"],
            TenantMember.user_id == ctx["user_id"],
        )
    )
    if member is None or not member.file_access:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="文件管理需向平台超管申请权限，审批通过后可用",
        )
    return ctx


def require_file_scope(
    tenant_id: int | None = Query(default=None, description="超管可指定目标租户"),
    ctx: dict = Depends(require_tenant),
    db: Session = Depends(get_db),
) -> dict:
    """文件管理第一期仅超管：允许在平台视角按租户切换根目录。"""
    ctx = resolve_scope(tenant_id, ctx, db)
    if not is_super_admin({"platform_role": ctx["platform_role"]}):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="文件管理仅平台管理员可用")
    return ctx
