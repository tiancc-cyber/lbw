"""租户内成员管理：owner/admin 可管理本租户用户。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.deps import require_role
from ..core.security import hash_password
from ..database import get_db
from ..models.entities import AuditLog, TenantMember, User
from ..schemas.dto import MemberPasswordReset, TenantUserCreate, TenantUserOut

router = APIRouter(prefix="/api/tenant-users", tags=["tenant-users"])

VALID_ROLES = {"owner", "admin", "editor", "viewer"}


def _assignable(ctx: dict) -> set[str]:
    if ctx["platform_role"] == "super_admin":
        return VALID_ROLES
    return {"owner": {"admin", "editor", "viewer"}, "admin": {"editor", "viewer"}}.get(ctx["role"], set())


def _can_manage(ctx: dict, user: User, member: TenantMember) -> bool:
    return (user.id != ctx["user_id"] and user.platform_role == "user"
            and member.role in _assignable(ctx))


def _membership_counts(db, ids):
    # 密码属于账号。只统计关联数量，不向租户暴露其他租户信息。
    return dict(db.execute(
        select(TenantMember.user_id, func.count()).execution_options(skip_tenant_filter=True)
        .where(TenantMember.user_id.in_(ids), TenantMember.deleted_at.is_(None))
        .group_by(TenantMember.user_id)
    ).all()) if ids else {}


def _target(db, ctx, user_id):
    pair = (db.query(User, TenantMember).join(TenantMember, TenantMember.user_id == User.id)
            .filter(User.id == user_id, User.deleted_at.is_(None),
                    TenantMember.tenant_id == ctx["tenant_id"], TenantMember.deleted_at.is_(None))
            .with_for_update().first())
    if pair is None:
        raise HTTPException(404, "成员不存在")
    if not _can_manage(ctx, *pair):
        raise HTTPException(403, "无权管理该成员，请在个人中心修改自己的密码")
    return pair


@router.get("", response_model=list[TenantUserOut], summary="本租户成员列表")
def list_members(
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin", "editor", "viewer")),
):
    pairs = (db.query(User, TenantMember).join(TenantMember, TenantMember.user_id == User.id)
             .filter(TenantMember.tenant_id == ctx["tenant_id"], TenantMember.deleted_at.is_(None),
                     User.deleted_at.is_(None)).order_by(User.id).all())
    counts = _membership_counts(db, [u.id for u, m in pairs if _can_manage(ctx, u, m)])
    return [TenantUserOut(
        id=u.id, account=u.account, display_name=u.display_name, status=u.status, role=m.role,
        is_self=u.id == ctx["user_id"], can_manage=_can_manage(ctx, u, m),
        can_reset=_can_manage(ctx, u, m) and counts.get(u.id) == 1,
    ) for u, m in pairs]


@router.put("/{user_id}/password", summary="重置本租户专属成员的密码")
def reset_password(user_id: int, payload: MemberPasswordReset,
                   db: Session = Depends(get_db), ctx: dict = Depends(require_role("owner", "admin"))):
    user, _ = _target(db, ctx, user_id)
    if _membership_counts(db, [user_id]).get(user_id) != 1:
        raise HTTPException(403, "此账号关联多个租户，请由本人或平台管理员修改密码")
    user.password_hash = hash_password(payload.new_password)
    db.add(AuditLog(tenant_id=ctx["tenant_id"], actor_id=ctx["user_id"],
                    action="member.password_reset", detail={"user_id": user_id}))
    db.commit()
    return {"message": "密码已重置"}


@router.post("", response_model=TenantUserOut, summary="创建本租户用户")
def create_member(
    payload: TenantUserCreate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin")),
):
    if payload.role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="角色无效")
    if payload.role not in _assignable(ctx):
        raise HTTPException(403, "不能分配此角色")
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
    user, member = _target(db, ctx, user_id)
    if role not in _assignable(ctx):
        raise HTTPException(403, "不能分配此角色")
    member.role = role
    db.commit()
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
    user, member = _target(db, ctx, user_id)
    db.delete(member)
    db.commit()
    return {"message": "已移除"}
