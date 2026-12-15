"""登录、租户切换与当前用户信息。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from ..core.deps import get_current_user, is_super_admin, require_tenant
from .media import COOKIE, set_media_session
from ..core.security import create_access_token, hash_password, verify_password
from ..database import get_db
from ..models.entities import Tenant, TenantMember, User
from ..schemas.dto import LoginRequest, PasswordChange, TenantSwitchRequest, TokenResponse
from ..services.branding import get_platform_branding, get_tenant_branding

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _token_response(user: User, tenants: list[int], current_tenant: int | None) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user.id, tenants, user.platform_role),
        tenants=tenants,
        current_tenant=current_tenant,
        platform_role=user.platform_role,
        display_name=user.display_name,
        is_super_admin=user.platform_role == "super_admin",
    )


def _memberships(db: Session, user: User) -> list[int]:
    tenants = db.query(Tenant.id).filter(Tenant.status == 1, Tenant.deleted_at.is_(None))
    if user.platform_role != "super_admin":
        tenants = tenants.join(TenantMember, TenantMember.tenant_id == Tenant.id).filter(
            TenantMember.user_id == user.id, TenantMember.deleted_at.is_(None))
    return [row.id for row in tenants.order_by(Tenant.id)]


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.account == payload.account, User.status == 1, User.deleted_at.is_(None)).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="账号或密码错误")
    tenants = _memberships(db, user)
    current = tenants[0] if tenants else None
    set_media_session(response, request, user.id, current)
    return _token_response(user, tenants, current)


@router.post("/switch-tenant", response_model=TokenResponse)
def switch_tenant(
    payload: TenantSwitchRequest, request: Request, response: Response,
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db_user = db.query(User).filter(User.id == user["id"]).first()
    if db_user is None or db_user.status != 1:
        raise HTTPException(status_code=401, detail="账号不可用")
    tenants = _memberships(db, db_user)
    if payload.tenant_id not in tenants:
        raise HTTPException(status_code=403, detail="无权访问该租户")
    set_media_session(response, request, db_user.id, payload.tenant_id)
    return _token_response(db_user, tenants, payload.tenant_id)


@router.post("/password")
def change_password(
    payload: PasswordChange, response: Response,
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db_user = db.query(User).filter(User.id == user["id"]).first()
    if db_user is None or not verify_password(payload.old_password, db_user.password_hash):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    db_user.password_hash = hash_password(payload.new_password)
    db.commit()
    response.delete_cookie(COOKIE)
    return {"message": "密码已修改"}


@router.get("/me")
def me(
    request: Request, response: Response,
    user: dict = Depends(get_current_user),
    ctx: dict = Depends(require_tenant),
    db: Session = Depends(get_db),
):
    set_media_session(response, request, ctx["user_id"], ctx["tenant_id"])
    tenant_branding = get_tenant_branding(db, ctx["tenant_id"])
    return {
        "user_id": user["id"],
        "platform_role": user["platform_role"],
        "tenant_id": ctx["tenant_id"],
        "tenant_role": ctx["role"],
        "tenant_name": db.get(Tenant, ctx["tenant_id"]).name,
        "tenants": user["tenant_ids"],
        "is_super_admin": is_super_admin(user),
        # 平台品牌与客户品牌分离：前端按「平台视角 / 客户视角」选用，
        # 避免超管在平台视角看到某个客户的官网名称。
        "platform_branding": get_platform_branding(db),
        "tenant_branding": tenant_branding,
        "branding": tenant_branding,  # 兼容旧字段
    }

@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"message": "已退出"}
