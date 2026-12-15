"""官网配置、FTP 凭据与封面上传。密码只写不读。"""
from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..core.deps import require_role, require_scope_role, is_super_admin
from ..core.security import encrypt_credential
from ..database import get_db
from ..models.entities import AuditLog, FtpCredential, SiteConfig
from ..schemas.dto import FtpCredentialCreate, FtpCredentialOut, FtpCredentialUpdate, SiteConfigCreate, SiteConfigOut, SiteConfigUpdate
from ..storage import get_storage
from ..services.site_source import check_site_root, describe_site, allocate_source, local_target_path
from ..config import settings

router = APIRouter(prefix="/api/site", tags=["site"])


@router.get("", response_model=SiteConfigOut | None)
def get_site(db: Session = Depends(get_db), ctx: dict = Depends(require_role("owner", "admin", "editor", "viewer"))):
    site = db.query(SiteConfig).filter(SiteConfig.status == 1).first()
    return describe_site(db, site) if site else None


@router.put("", response_model=SiteConfigOut)
def upsert_site(
    payload: SiteConfigCreate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin")),
):
    site = db.query(SiteConfig).first()
    if site is None:
        site = SiteConfig(tenant_id=ctx["tenant_id"], source_path=allocate_source(db, ctx["tenant_id"]))
        db.add(site)
    source = (payload.source_path or "").strip() or None
    if payload.source_path is not None and source != site.source_path:
        if not is_super_admin(ctx):
            raise HTTPException(403, "官网文件根目录由平台管理员分配")
        if source:
            try:
                check_site_root(db, ctx["tenant_id"], source)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        site.source_path = source
    if "target_path" in payload.model_fields_set and payload.target_path != site.target_path:
        if settings.deploy_driver == "local" and not is_super_admin(ctx):
            raise HTTPException(403, "本机部署目录由平台管理员分配")
        site.target_path = payload.target_path
        if settings.deploy_driver == "local":
            try:
                local_target_path(db, site)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
    name = payload.site_name.strip()
    if len(name) > 128:
        raise HTTPException(400, "品牌名最多 128 个字符")
    if not name:
        raise HTTPException(400, "请填写品牌名")
    address = (payload.site_url or payload.domain or "").strip().rstrip("/")
    if address:
        from pydantic import HttpUrl, ValidationError
        try:
            url = HttpUrl(address if "://" in address else "https://" + address)
        except ValidationError:
            raise HTTPException(400, "请填写有效的官网地址")
        if url.username or url.password or url.query or url.fragment:
            raise HTTPException(400, "官网地址不能含账号、密码、参数或锚点")
        address = str(url).rstrip("/")
    if len(address) > 255:
        raise HTTPException(400, "官网地址过长")
    site.site_name = name
    site.domain = site.site_url = address or None
    site.brand_json = {**(site.brand_json or {}), **payload.brand_json,
                       "brand_name": name, "site_name": name, "domain": address, "site_url": address}
    db.commit()
    db.refresh(site)
    return describe_site(db, site)


@router.get("/ftp", response_model=FtpCredentialOut | None)
def get_ftp(db: Session = Depends(get_db), ctx: dict = Depends(require_role("owner", "admin"))):
    row = db.query(FtpCredential).first()
    if row is None:
        return None
    return FtpCredentialOut(
        id=row.id, host=row.host, port=row.port, username=row.username,
        remote_path=row.remote_path, key_version=row.key_version,
        password_set=bool(row.password_enc), password_updated_at=row.updated_at, status=row.status,
    )


@router.put("/ftp", response_model=FtpCredentialOut)
def upsert_ftp(
    payload: FtpCredentialCreate | FtpCredentialUpdate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin")),
):
    row = db.query(FtpCredential).first()
    if settings.production and not is_super_admin(ctx) and row and (
        (payload.host and payload.host != row.host) or (payload.port and payload.port != row.port)
    ) and not payload.password:
        raise HTTPException(400, "更改部署地址需要重新输入该站点密码")
    data = payload.model_dump(exclude_unset=True)
    password = data.pop("password", None)
    if row is None:
        if not password:
            raise HTTPException(status_code=400, detail="首次配置必须填写密码")
        row = FtpCredential(tenant_id=ctx["tenant_id"])
        db.add(row)
    for key, value in data.items():
        if value is not None:
            setattr(row, key, value)
    if password:
        row.password_enc = encrypt_credential(password, ctx["tenant_id"])
        row.key_version = 1
    row.status = 1
    db.add(AuditLog(tenant_id=ctx["tenant_id"], actor_id=ctx["user_id"],
                    action="credential.update", detail={"credential_id": row.id or 0}, ip=""))
    db.commit()
    db.refresh(row)
    return FtpCredentialOut(
        id=row.id, host=row.host, port=row.port, username=row.username,
        remote_path=row.remote_path, key_version=row.key_version,
        password_set=bool(row.password_enc), password_updated_at=row.updated_at, status=row.status,
    )


@router.post("/upload")
async def upload_cover(
    file: UploadFile = File(...),
    ctx: dict = Depends(require_scope_role("owner", "admin", "editor")),
):
    suffixes = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
    suffix = suffixes.get(file.content_type)
    if not suffix:
        raise HTTPException(status_code=400, detail="仅支持 jpg/png/webp/gif 图片")
    limit = 8 * 1024 * 1024
    data = await file.read(limit + 1)
    if not data or len(data) > limit:
        raise HTTPException(status_code=400, detail="图片不能为空或超过 8MB")
    key = f"covers/{ctx['tenant_id']}/{uuid4().hex}.{suffix}"
    storage = get_storage()
    storage.save(key, data)
    return {"key": key, "url": storage.url(key)}
