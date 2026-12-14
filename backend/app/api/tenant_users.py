"""租户内成员管理：owner/admin 可管理本租户用户。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.deps import require_role
from ..core.security import hash_password
from ..database import get_db
from ..models.entities import TenantMember, User
from ..schemas.dto import TenantUserCreate, TenantUserOut

router = APIRouter(prefix="/api/tenant-users", tags=["tenant-users"])

VALID_ROLES = {"owner", "admin", "editor", "viewer"}


@router.get("", response_model=list[TenantUserOut], summary="本租户成员列表")
def list_members(
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin", "editor", "viewer")),
):
    members = db.query(TenantMember).filter(TenantMember.tenant_id == ctx["tenant_id"]).all()
    result = []
    for m in members:
        u = db.query(User).filter(User.id == m.user_id).first()
        if u:
            result.append(TenantUserOut(
                id=u.id, account=u.account, display_name=u.display_name,
                status=u.status, role=m.role,
            ))
    return result


@router.post("", response_model=TenantUserOut, summary="创建本租户用户")
def create_member(
    payload: TenantUserCreate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin")),
):
    if payload.role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="角色无效")
    if db.query(User).filter(User.account == payload.account).first():
        raise HTTPException(status_code=400, detail="账号已存在")
    user = User(
        account=payload.account,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
        platform_role="user",
        status=1,
    )
    db.add(user)
    db.flush()
    db.add(TenantMember(tenant_id=ctx["tenant_id"], user_id=user.id, role=payload.role))
    db.commit()
    return TenantUserOut(
        id=user.id, account=user.account, display_name=user.display_name,
        status=user.status, role=payload.role,
    )


@router.put("/{user_id}/role", response_model=TenantUserOut, summary="修改本租户成员角色")
def update_role(
    user_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin")),
):
    role = payload.get("role")
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="角色无效")
    member = db.query(TenantMember).filter(
        TenantMember.tenant_id == ctx["tenant_id"], TenantMember.user_id == user_id
    ).first()
    if member is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    member.role = role
    db.commit()
    user = db.query(User).filter(User.id == user_id).first()
    return TenantUserOut(
        id=user.id, account=user.account, display_name=user.display_name,
        status=user.status, role=member.role,
    )


@router.delete("/{user_id}", summary="移除本租户成员")
def remove_member(
    user_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin")),
):
    member = db.query(TenantMember).filter(
        TenantMember.tenant_id == ctx["tenant_id"], TenantMember.user_id == user_id
    ).first()
    if member is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    db.delete(member)
    db.commit()
    return {"message": "已移除"}
