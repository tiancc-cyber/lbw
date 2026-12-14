"""租户上传素材。图片、视频和 iframe 用独立只读凭证，业务接口仍需 Bearer。"""
from datetime import datetime, timedelta, timezone
import mimetypes
import re

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..core.deps import get_current_user
from ..database import get_db
from ..storage import get_storage
from ..models.entities import Tenant, TenantMember, User

router = APIRouter()
COOKIE = "ops_media"


def set_media_session(response: Response, request: Request, uid: int, tid: int | None) -> None:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    ticket = jwt.encode({"aud": "ops-media", "sub": str(uid), "tid": tid, "exp": expires},
                        settings.jwt_secret, algorithm="HS256")
    response.set_cookie(COOKIE, ticket, expires=expires, httponly=True,
                        secure=settings.production or request.url.scheme == "https", samesite="lax")


def check_media_access(request: Request, db: Session, tid: int) -> None:
    auth = request.headers.get("authorization")
    if auth:
        identity = get_current_user(auth, db)
        uid = identity["id"]
        try:
            current = int(request.headers.get("x-tenant-id") or next(iter(identity["tenant_ids"]), 0))
        except ValueError:
            raise HTTPException(400, "租户编号无效") from None
        if identity["platform_role"] != "super_admin" and tid not in identity["tenant_ids"]:
            raise HTTPException(403, "无权访问该素材")
    else:
        try:
            claims = jwt.decode(request.cookies.get(COOKIE, ""), settings.jwt_secret,
                                algorithms=["HS256"], audience="ops-media")
            uid, current = int(claims["sub"]), claims["tid"]
        except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
            raise HTTPException(401, "请登录后查看素材") from None
    user = db.get(User, uid)
    if not user or user.status != 1 or user.deleted_at:
        raise HTTPException(401, "账号不可用")
    if user.platform_role == "super_admin":
        return
    if current != tid or not db.query(TenantMember).join(Tenant, TenantMember.tenant_id == Tenant.id).filter(
        TenantMember.user_id == uid, TenantMember.tenant_id == tid, TenantMember.deleted_at.is_(None),
        Tenant.status == 1, Tenant.deleted_at.is_(None),
    ).first():
        raise HTTPException(403, "无权访问该素材")


@router.get("/files/{folder}/{tid}/{name}")
def media_file(folder: str, tid: int, name: str, request: Request, db: Session = Depends(get_db)):
    check_media_access(request, db, tid)
    if folder not in {"covers", "wechat-covers", "douyin-images", "social-videos"}:
        raise HTTPException(404, "素材不存在")
    suffix = r"mp4" if folder == "social-videos" else r"png|jpe?g|gif|webp|bmp"
    if not re.fullmatch(rf"[a-zA-Z0-9_-]+[.]({suffix})", name, re.I):
        raise HTTPException(404, "素材不存在")
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if settings.storage_driver == "minio":
        from minio.error import S3Error
        from fastapi.responses import StreamingResponse
        storage = get_storage()
        try:
            obj = storage.client.get_object(storage.bucket, f"{folder}/{tid}/{name}")
        except S3Error as exc:
            if exc.code in ("NoSuchKey", "NoSuchObject"):
                raise HTTPException(404, "素材不存在") from exc
            raise

        def chunks():
            try:
                yield from obj.stream(64 * 1024)
            finally:
                obj.close()
                obj.release_conn()

        return StreamingResponse(chunks(), media_type=mimetypes.guess_type(name)[0], headers=headers)
    root = settings.path(settings.storage_local_dir).resolve()
    path = root / folder / str(tid) / name
    if path.resolve() != path or not path.is_file():
        raise HTTPException(404, "素材不存在")
    return FileResponse(path, headers=headers)


def check_upload_refs(tid: int, body: str | None, cover: str | None = None) -> None:
    """拒绝将其他租户的上传对象引用写入正文或封面。官网导入的相对路径仍可使用。"""
    refs = re.findall(r"/files/((?:covers|douyin-images|wechat-covers|social-videos)/[^\s\"'<>)]*)", body or "")
    if cover and cover.startswith(("covers/", "douyin-images/", "wechat-covers/", "social-videos/")):
        refs.append(cover)
    for key in refs:
        if not re.fullmatch(rf"(?:covers|douyin-images|wechat-covers|social-videos)/{tid}/[a-zA-Z0-9_-]+\.[a-zA-Z0-9]+", key):
            raise HTTPException(400, "请使用当前租户上传的素材")
