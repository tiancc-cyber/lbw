"""平台管理接口（仅 super_admin）：租户与用户总览、跨租户管理。"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.deps import get_current_user, require_platform_admin
from ..core.security import hash_password
from ..database import get_db
from ..services.site_source import describe_site, allocate_source
from ..models.entities import (
    DeployTask,
    FileAccessRequest,
    FtpCredential,
    NewsArticle,
    SiteConfig,
    Tenant,
    TenantMember,
    User,
)
from ..schemas.dto import (
    BrandingUpdate,
    CustomerConfigOut,
    CustomerSummary,
    FileAccessRequestOut,
    FtpCredentialOut,
    OverviewOut,
    SiteConfigOut,
    TenantAssignment,
    TenantCreate,
    TenantBrandingUpdate,
    TenantOut,
    TenantUpdate,
    TenantUserCreate,
    TenantUserOut,
    UserCreate,
    UserOut,
    UserUpdate,
)
from ..services.branding import get_platform_branding, save_platform_branding

router = APIRouter(prefix="/api/platform", tags=["platform"])


def _unscoped(stmt):
    """平台级查询显式绕过租户过滤。"""
    return stmt.execution_options(skip_tenant_filter=True)


def _count(db: Session, model, **filters) -> int:
    stmt = select(func.count()).select_from(model)
    for key, value in filters.items():
        stmt = stmt.where(getattr(model, key) == value)
    return db.scalar(_unscoped(stmt)) or 0


@router.get("/branding", summary="平台品牌（平台视角专用）")
def platform_branding(
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    return get_platform_branding(db)


@router.put("/branding", summary="保存平台品牌")
def update_platform_branding(
    payload: BrandingUpdate,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    return save_platform_branding(db, payload.model_dump(exclude_unset=True))


@router.get("/overview", response_model=OverviewOut, summary="平台总览统计")
def overview(
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    return OverviewOut(
        tenant_count=_count(db, Tenant),
        active_tenant_count=_count(db, Tenant, status=1),
        user_count=_count(db, User),
        article_count=_count(db, NewsArticle),
        online_article_count=_count(db, NewsArticle, status=3),
        deploy_count=_count(db, DeployTask),
    )


@router.get("/customers", response_model=list[CustomerSummary], summary="客户数据总览")
def list_customers(
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """按客户维度汇总数据与配置状态，供平台方一眼看清所有客户。密码不回显。"""
    tenants = db.scalars(_unscoped(select(Tenant).order_by(Tenant.id))).all()
    result = []
    for t in tenants:
        site = db.scalar(_unscoped(select(SiteConfig).where(SiteConfig.tenant_id == t.id)))
        ftp = db.scalar(_unscoped(select(FtpCredential).where(FtpCredential.tenant_id == t.id)))
        brand = (site.brand_json or {}) if site else {}
        last_article = db.scalar(
            _unscoped(select(func.max(NewsArticle.updated_at)).where(NewsArticle.tenant_id == t.id))
        )
        last_deploy = db.scalar(
            _unscoped(select(func.max(DeployTask.created_at)).where(DeployTask.tenant_id == t.id))
        )
        result.append(
            CustomerSummary(
                tenant_id=t.id,
                name=t.name,
                status=t.status,
                site_name=site.site_name if site else None,
                domain=site.domain if site else None,
                brand_name=brand.get("brand_name"),
                deploy_state=describe_site(db, site).deploy_state if site else "pending",
                ftp_configured=bool(ftp and ftp.password_enc),
                ftp_host=ftp.host if ftp else None,
                user_count=_count(db, TenantMember, tenant_id=t.id),
                article_count=_count(db, NewsArticle, tenant_id=t.id),
                online_count=_count(db, NewsArticle, tenant_id=t.id, status=3),
                draft_count=_count(db, NewsArticle, tenant_id=t.id, status=1),
                deploy_count=_count(db, DeployTask, tenant_id=t.id),
                success_deploy_count=_count(db, DeployTask, tenant_id=t.id, status="success"),
                last_article_at=last_article,
                last_deploy_at=last_deploy,
            )
        )
    return result


@router.get("/file-access-requests", response_model=list[FileAccessRequestOut], summary="文件管理权限申请列表")
def list_file_access_requests(
    status: str | None = Query(None, description="pending/approved/rejected"),
    tenant_id: int | None = Query(None),
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    stmt = _unscoped(select(FileAccessRequest)).order_by(FileAccessRequest.id.desc())
    if status:
        stmt = stmt.where(FileAccessRequest.status == status)
    if tenant_id is not None:
        stmt = stmt.where(FileAccessRequest.tenant_id == tenant_id)
    rows = db.scalars(stmt).all()
    tenant_names = {t.id: t.name for t in db.scalars(_unscoped(select(Tenant))).all()}
    users = {u.id: u for u in db.scalars(_unscoped(select(User))).all()} if rows else {}
    return [
        FileAccessRequestOut(
            id=r.id, tenant_id=r.tenant_id, tenant_name=tenant_names.get(r.tenant_id, ""),
            user_id=r.user_id, account=users[r.user_id].account if r.user_id in users else "",
            display_name=users[r.user_id].display_name if r.user_id in users else None,
            reason=r.reason, status=r.status, review_note=r.review_note,
            reviewer_id=r.reviewer_id, reviewed_at=r.reviewed_at, created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/file-access-requests/{request_id}/approve", summary="批准文件管理权限")
def approve_file_access(
    request_id: int,
    admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    req = db.scalar(_unscoped(select(FileAccessRequest).where(FileAccessRequest.id == request_id)))
    if req is None:
        raise HTTPException(status_code=404, detail="申请不存在")
    if req.status != "pending":
        raise HTTPException(status_code=400, detail="该申请已处理")
    member = db.scalar(
        _unscoped(
            select(TenantMember).where(
                TenantMember.tenant_id == req.tenant_id, TenantMember.user_id == req.user_id
            )
        )
    )
    if member is None or member.role not in ("owner", "admin"):
        raise HTTPException(status_code=400, detail="申请人已不是该客户管理员")
    member.file_access = 1
    req.status = "approved"
    req.reviewer_id = admin["id"]
    req.reviewed_at = datetime.utcnow()
    db.commit()
    return {"message": "已授权文件管理权限", "id": req.id, "status": req.status}


@router.post("/file-access-requests/{request_id}/reject", summary="驳回文件管理权限申请")
def reject_file_access(
    request_id: int,
    payload: dict = Body(default={}),
    admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    req = db.scalar(_unscoped(select(FileAccessRequest).where(FileAccessRequest.id == request_id)))
    if req is None:
        raise HTTPException(status_code=404, detail="申请不存在")
    if req.status != "pending":
        raise HTTPException(status_code=400, detail="该申请已处理")
    note = str(payload.get("review_note") or payload.get("note") or "").strip()[:255]
    req.status = "rejected"
    req.review_note = note or None
    req.reviewer_id = admin["id"]
    req.reviewed_at = datetime.utcnow()
    db.commit()
    return {"message": "已驳回申请", "id": req.id, "status": req.status}


@router.put("/tenants/{tenant_id}/members/{user_id}/file-access", summary="超管直接授予或收回文件管理权限")
def set_member_file_access(
    tenant_id: int,
    user_id: int,
    payload: dict = Body(...),
    admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    enabled = bool(payload.get("enabled"))
    member = db.scalar(
        _unscoped(
            select(TenantMember).where(
                TenantMember.tenant_id == tenant_id, TenantMember.user_id == user_id
            )
        )
    )
    if member is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    if enabled and member.role not in ("owner", "admin"):
        raise HTTPException(status_code=400, detail="仅客户负责人或管理员可被授权")
    member.file_access = 1 if enabled else 0
    if enabled:
        latest = db.scalar(
            _unscoped(
                select(FileAccessRequest)
                .where(FileAccessRequest.tenant_id == tenant_id, FileAccessRequest.user_id == user_id)
                .order_by(FileAccessRequest.id.desc())
            )
        )
        if latest is not None and latest.status == "pending":
            latest.status = "approved"
            latest.reviewer_id = admin["id"]
            latest.reviewed_at = datetime.utcnow()
    db.commit()
    return {
        "message": "已授予文件管理权限" if enabled else "已收回文件管理权限",
        "file_access": member.file_access,
    }


@router.get("/tenants/{tenant_id}/config", response_model=CustomerConfigOut, summary="查看客户完整配置（脱敏）")
def customer_config(
    tenant_id: int,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    tenant = db.scalar(_unscoped(select(Tenant).where(Tenant.id == tenant_id)))
    if tenant is None:
        raise HTTPException(status_code=404, detail="租户不存在")
    site = db.scalar(_unscoped(select(SiteConfig).where(SiteConfig.tenant_id == tenant_id)))
    ftp = db.scalar(_unscoped(select(FtpCredential).where(FtpCredential.tenant_id == tenant_id)))
    members = db.scalars(
        _unscoped(select(TenantMember).where(TenantMember.tenant_id == tenant_id))
    ).all()
    user_ids = [m.user_id for m in members]
    users = {
        u.id: u
        for u in db.scalars(_unscoped(select(User).where(User.id.in_(user_ids)))).all()
    } if user_ids else {}

    ftp_out = None
    if ftp:
        ftp_out = FtpCredentialOut(
            id=ftp.id, host=ftp.host, port=ftp.port, username=ftp.username,
            remote_path=ftp.remote_path, key_version=ftp.key_version,
            password_set=bool(ftp.password_enc), password_updated_at=ftp.updated_at, status=ftp.status,
        )
    return CustomerConfigOut(
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        site=describe_site(db, site) if site else None,
        ftp=ftp_out,
        members=[
            {
                "user_id": m.user_id,
                "account": users[m.user_id].account if m.user_id in users else "",
                "display_name": users[m.user_id].display_name if m.user_id in users else None,
                "role": m.role,
                "file_access": m.file_access,
            }
            for m in members
        ],
    )


@router.get("/tenants/{tenant_id}/members", response_model=list[TenantUserOut], summary="客户成员列表")
def list_tenant_members(
    tenant_id: int,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    members = db.scalars(
        _unscoped(select(TenantMember).where(TenantMember.tenant_id == tenant_id))
    ).all()
    result = []
    for m in members:
        u = db.scalar(_unscoped(select(User).where(User.id == m.user_id)))
        if u:
            result.append(TenantUserOut(
                id=u.id, account=u.account, display_name=u.display_name,
                status=u.status, role=m.role, file_access=m.file_access,
            ))
    return result


@router.post("/tenants/{tenant_id}/members", response_model=TenantUserOut, summary="新建客户成员")
def create_tenant_member(
    tenant_id: int,
    payload: TenantUserCreate,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    if db.scalar(_unscoped(select(Tenant).where(Tenant.id == tenant_id))) is None:
        raise HTTPException(status_code=404, detail="租户不存在")
    if db.scalar(_unscoped(select(User).where(User.account == payload.account))) is not None:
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
    db.add(TenantMember(tenant_id=tenant_id, user_id=user.id, role=payload.role))
    db.commit()
    return TenantUserOut(
        id=user.id, account=user.account, display_name=user.display_name,
        status=user.status, role=payload.role,
    )


@router.put("/tenants/{tenant_id}/members/{user_id}/role", response_model=TenantUserOut, summary="修改客户成员角色")
def update_tenant_member_role(
    tenant_id: int,
    user_id: int,
    payload: dict,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    role = payload.get("role")
    if role not in ("owner", "admin", "editor", "viewer"):
        raise HTTPException(status_code=400, detail="角色无效")
    member = db.scalar(
        _unscoped(
            select(TenantMember).where(
                TenantMember.tenant_id == tenant_id, TenantMember.user_id == user_id
            )
        )
    )
    if member is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    member.role = role
    db.commit()
    u = db.scalar(_unscoped(select(User).where(User.id == user_id)))
    return TenantUserOut(
        id=u.id, account=u.account, display_name=u.display_name,
        status=u.status, role=member.role,
    )


@router.delete("/tenants/{tenant_id}/members/{user_id}", summary="移除客户成员")
def remove_tenant_member(
    tenant_id: int,
    user_id: int,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    member = db.scalar(
        _unscoped(
            select(TenantMember).where(
                TenantMember.tenant_id == tenant_id, TenantMember.user_id == user_id
            )
        )
    )
    if member is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    db.delete(member)
    db.commit()
    return {"message": "已移除"}


@router.get("/tenants", response_model=list[TenantOut], summary="租户列表")
def list_tenants(
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    tenants = db.scalars(_unscoped(select(Tenant).order_by(Tenant.id))).all()
    result = []
    for t in tenants:
        result.append(
            TenantOut(
                id=t.id,
                name=t.name,
                status=t.status,
                user_count=_count(db, TenantMember, tenant_id=t.id),
                article_count=_count(db, NewsArticle, tenant_id=t.id),
                deploy_count=_count(db, DeployTask, tenant_id=t.id),
                created_at=t.created_at,
            )
        )
    return result


@router.post("/tenants", response_model=TenantOut, summary="新建租户")
def create_tenant(
    payload: TenantCreate,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    tenant = Tenant(name=payload.name, status=1)
    db.add(tenant)
    db.flush()
    db.add(
        SiteConfig(
            tenant_id=tenant.id,
            site_name=payload.name,
            source_path=allocate_source(db, tenant.id),
            brand_json={"brand_name": payload.name, "default_cover": ""},
            status=1,
        )
    )
    db.commit()
    return TenantOut(
        id=tenant.id, name=tenant.name, status=tenant.status,
        user_count=0, article_count=0, deploy_count=0, created_at=tenant.created_at,
    )


@router.put("/tenants/{tenant_id}", response_model=TenantOut, summary="编辑租户")
def update_tenant(
    tenant_id: int,
    payload: TenantUpdate,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    tenant = db.scalar(_unscoped(select(Tenant).where(Tenant.id == tenant_id)))
    if tenant is None:
        raise HTTPException(status_code=404, detail="租户不存在")
    if payload.name is not None:
        tenant.name = payload.name
    if payload.status is not None:
        tenant.status = payload.status
    db.commit()
    return TenantOut(
        id=tenant.id, name=tenant.name, status=tenant.status,
        user_count=_count(db, TenantMember, tenant_id=tenant.id),
        article_count=_count(db, NewsArticle, tenant_id=tenant.id),
        deploy_count=_count(db, DeployTask, tenant_id=tenant.id),
        created_at=tenant.created_at,
    )


def _user_out(db: Session, user: User) -> UserOut:
    members = db.scalars(
        _unscoped(select(TenantMember).where(TenantMember.user_id == user.id))
    ).all()
    tenant_names = {
        t.id: t.name
        for t in db.scalars(_unscoped(select(Tenant))).all()
    }
    return UserOut(
        id=user.id,
        account=user.account,
        display_name=user.display_name,
        platform_role=user.platform_role,
        status=user.status,
        created_at=user.created_at,
        tenants=[
            {"tenant_id": m.tenant_id, "tenant_name": tenant_names.get(m.tenant_id, ""), "role": m.role}
            for m in members
        ],
    )


@router.get("/users", response_model=list[UserOut], summary="用户列表（可筛选平台自有/全部）")
def list_users(
    scope: str = Query("platform", description="platform=平台自有用户，all=全部用户"),
    keyword: str | None = Query(None, description="账号或姓名关键字"),
    tenant_id: int | None = Query(None, description="只看某租户成员"),
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    stmt = _unscoped(select(User))
    if scope == "platform":
        # 平台自有：平台管理员，或不属任何租户的成员（客户的用户归到客户详情管理）
        member_user_ids = {
            m.user_id for m in db.scalars(_unscoped(select(TenantMember))).all()
        }
        stmt = stmt.where(
            (User.platform_role == "super_admin") | (User.id.notin_(member_user_ids))
        )
    if tenant_id is not None:
        ids = [
            m.user_id
            for m in db.scalars(_unscoped(select(TenantMember).where(TenantMember.tenant_id == tenant_id))).all()
        ]
        stmt = stmt.where(User.id.in_(ids)) if ids else stmt.where(User.id.in_([-1]))
    users = db.scalars(stmt.order_by(User.id)).all()
    result = [_user_out(db, u) for u in users]
    if keyword:
        kw = keyword.lower()
        result = [
            u for u in result
            if kw in u.account.lower() or kw in (u.display_name or "").lower()
        ]
    return result


@router.post("/users", response_model=UserOut, summary="新建用户")
def create_user(
    payload: UserCreate,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    exists = db.scalar(_unscoped(select(User).where(User.account == payload.account)))
    if exists is not None:
        raise HTTPException(status_code=400, detail="账号已存在")
    user = User(
        account=payload.account,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
        platform_role=payload.platform_role,
        status=1,
    )
    db.add(user)
    db.flush()
    if payload.tenant_id is not None:
        tenant = db.scalar(_unscoped(select(Tenant).where(Tenant.id == payload.tenant_id)))
        if tenant is None:
            raise HTTPException(status_code=404, detail="租户不存在")
        db.add(
            TenantMember(
                tenant_id=payload.tenant_id,
                user_id=user.id,
                role=payload.tenant_role,
            )
        )
    db.commit()
    return _user_out(db, user)


@router.put("/users/{user_id}", response_model=UserOut, summary="编辑用户")
def update_user(
    user_id: int,
    payload: UserUpdate,
    admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    user = db.scalar(_unscoped(select(User).where(User.id == user_id)))
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == admin["id"]:
        if payload.status is not None and payload.status != 1:
            raise HTTPException(status_code=400, detail="不能停用当前登录账号")
        if payload.platform_role is not None and payload.platform_role != "super_admin":
            raise HTTPException(status_code=400, detail="不能降级当前登录账号")
    if payload.display_name is not None:
        user.display_name = payload.display_name
    if payload.status is not None:
        user.status = payload.status
    if payload.platform_role is not None:
        user.platform_role = payload.platform_role
    if payload.password:
        user.password_hash = hash_password(payload.password)
    db.commit()
    return _user_out(db, user)


@router.post("/users/{user_id}/tenants", response_model=UserOut, summary="分配租户角色")
def assign_tenant(
    user_id: int,
    payload: TenantAssignment,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    user = db.scalar(_unscoped(select(User).where(User.id == user_id)))
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    tenant = db.scalar(_unscoped(select(Tenant).where(Tenant.id == payload.tenant_id)))
    if tenant is None:
        raise HTTPException(status_code=404, detail="租户不存在")
    member = db.scalar(
        _unscoped(
            select(TenantMember).where(
                TenantMember.user_id == user_id, TenantMember.tenant_id == payload.tenant_id
            )
        )
    )
    if member is None:
        db.add(TenantMember(tenant_id=payload.tenant_id, user_id=user_id, role=payload.role))
    else:
        member.role = payload.role
    db.commit()
    return _user_out(db, user)


@router.delete("/users/{user_id}/tenants/{tenant_id}", response_model=UserOut, summary="移除租户角色")
def remove_tenant(
    user_id: int,
    tenant_id: int,
    _admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    member = db.scalar(
        _unscoped(
            select(TenantMember).where(
                TenantMember.user_id == user_id, TenantMember.tenant_id == tenant_id
            )
        )
    )
    if member is not None:
        db.delete(member)
        db.commit()
    user = db.scalar(_unscoped(select(User).where(User.id == user_id)))
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    return _user_out(db, user)


@router.put("/tenants/{tenant_id}/branding", summary="平台管理员修改客户后台品牌")
def update_tenant_branding(
    tenant_id: int,
    payload: TenantBrandingUpdate,
    admin: dict = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    site = db.scalar(_unscoped(select(SiteConfig).where(SiteConfig.tenant_id == tenant_id)))
    if site is None:
        raise HTTPException(status_code=404, detail="该租户未配置官网")
    brand = dict(site.brand_json or {})
    data = payload.model_dump(exclude_unset=True) if hasattr(payload, "model_dump") else {}
    for key in ("platform_name", "logo_url", "primary_color"):
        if key in data and data[key] is not None:
            brand[key] = data[key]
    site.brand_json = brand
    db.commit()
    return {"message": "品牌配置已保存", "brand_json": site.brand_json}
