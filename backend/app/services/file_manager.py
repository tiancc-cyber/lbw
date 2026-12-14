"""官网文件浏览与编辑。

本机模式：直接浏览配置的官网源目录（site_source_dir），能看到真实的
assets 图片、页面与文件；FTP 模式：连客户服务器列目录、读写文件。
凭据仍来自租户的加密 FTP 配置，密码不回显。

注意：本机修改的是官网源文件，发布资讯仍输出到 deploy-preview 包，
不会反向覆盖这里的原始文件。
"""
from __future__ import annotations

import io
import posixpath
from datetime import datetime
from ftplib import FTP
from ..deploy.ftp import connect_ftp
from pathlib import Path

from ..config import settings
from ..core.security import decrypt_credential
from ..models.entities import FtpCredential


TEXT_SUFFIXES = {".html", ".htm", ".css", ".js", ".json", ".txt", ".md", ".xml", ".yml", ".yaml", ".svg"}
MAX_FILE_SIZE = 2 * 1024 * 1024
MAX_PREVIEW_SIZE = 12 * 1024 * 1024
PREVIEW_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico", ".svg"}


class LocalFileManager:
    def __init__(self, root: Path | None = None, root_label: str = "官网站点根目录") -> None:
        # 本机直接指向该租户配置的官网源目录，而不是发布后的预览包
        self.root = root or settings.path(settings.site_source_dir)
        # 对外展示的根目录标签（不暴露绝对磁盘路径）
        self.root_label = root_label

    def _resolve(self, rel: str) -> Path:
        path = (self.root / rel.lstrip("/")).resolve()
        if not str(path).startswith(str(self.root.resolve())):
            raise ValueError("路径越界")
        return path

    def list(self, rel: str) -> list[dict]:
        target = self._resolve(rel)
        if not target.exists() or not target.is_dir():
            return []
        items = []
        for p in sorted(target.iterdir(), key=lambda x: (x.is_file(), x.name)):
            items.append({
                "name": p.name,
                "path": (rel.rstrip("/") + "/" + p.name).lstrip("/"),
                "type": "dir" if p.is_dir() else "file",
                "size": p.stat().st_size if p.is_file() else 0,
                "modified": datetime.fromtimestamp(p.stat().st_mtime).isoformat(),
            })
        return items

    def read(self, rel: str) -> str:
        path = self._resolve(rel)
        if not path.is_file():
            raise ValueError("文件不存在")
        if path.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("文件超过 2MB，不支持在线编辑")
        return path.read_text(encoding="utf-8", errors="replace")

    def write(self, rel: str, content: str) -> None:
        path = self._resolve(rel)
        if not path.is_file():
            raise ValueError("文件不存在")
        path.write_text(content, encoding="utf-8")

    def read_bytes(self, rel: str) -> bytes:
        path = self._resolve(rel)
        if not path.is_file():
            raise ValueError("文件不存在")
        if path.stat().st_size > MAX_PREVIEW_SIZE:
            raise ValueError("文件超过 12MB，不支持在线预览")
        return path.read_bytes()


class FtpFileManager:
    def __init__(self, credential: dict) -> None:
        self.credential = credential
        self.base = posixpath.normpath(credential.get("remote_path") or "/")
        self.root_label = f"服务器目录 {self.base}"

    def _connect(self) -> FTP:
        return connect_ftp(self.credential)

    def _full(self, rel: str) -> str:
        return posixpath.join(self.base, rel.lstrip("/"))

    def list(self, rel: str) -> list[dict]:
        ftp = self._connect()
        try:
            ftp.cwd(self._full(rel))
            items = []
            for line in ftp.mlsd():
                name, facts = line
                if name in (".", ".."):
                    continue
                path = posixpath.join(rel.rstrip("/"), name).lstrip("/")
                items.append({
                    "name": name,
                    "path": path,
                    "type": "dir" if facts.get("type") == "dir" else "file",
                    "size": int(facts.get("size", 0)),
                    "modified": facts.get("modify", ""),
                })
            return sorted(items, key=lambda x: (x["type"] == "file", x["name"]))
        finally:
            try: ftp.quit()
            except Exception: ftp.close()

    def read(self, rel: str) -> str:
        ftp = self._connect()
        try:
            buf = io.BytesIO()
            ftp.retrbinary(f"RETR {self._full(rel)}", buf.write)
            if len(buf.getvalue()) > MAX_FILE_SIZE:
                raise ValueError("文件超过 2MB，不支持在线编辑")
            return buf.getvalue().decode("utf-8", errors="replace")
        finally:
            try: ftp.quit()
            except Exception: ftp.close()

    def write(self, rel: str, content: str) -> None:
        ftp = self._connect()
        try:
            ftp.storbinary(f"STOR {self._full(rel)}", io.BytesIO(content.encode("utf-8")))
        finally:
            try: ftp.quit()
            except Exception: ftp.close()

    def read_bytes(self, rel: str) -> bytes:
        ftp = self._connect()
        try:
            buf = io.BytesIO()
            ftp.retrbinary(f"RETR {self._full(rel)}", buf.write)
            if len(buf.getvalue()) > MAX_PREVIEW_SIZE:
                raise ValueError("文件超过 12MB，不支持在线预览")
            return buf.getvalue()
        finally:
            try: ftp.quit()
            except Exception: ftp.close()


def get_manager(tenant_id: int, db, driver: str | None = None) -> LocalFileManager | FtpFileManager:
    driver = driver or settings.deploy_driver
    if driver == "local":
        from ..models.entities import SiteConfig
        from .site_source import site_root_for_tenant
        cfg = db.query(SiteConfig).filter(SiteConfig.tenant_id == tenant_id).first()
        if cfg and cfg.source_path:
            return LocalFileManager(site_root_for_tenant(db, tenant_id), "官网站点根目录")
        if settings.production:
            raise ValueError("请先分配本租户的独立官网目录")
        # 兼容还没配置新字段的老租户：沿用环境默认目录，并在标签里明确提示
        return LocalFileManager(settings.path(settings.site_source_dir), "默认官网目录（未配置租户目录）")
    if driver == "ftp":
        row = db.query(FtpCredential).filter(FtpCredential.tenant_id == tenant_id).first()
        if row is None or not row.password_enc:
            raise ValueError("该租户未配置 FTP 凭据")
        return FtpFileManager({
            "host": row.host, "port": row.port, "username": row.username,
            "password": decrypt_credential(row.password_enc, tenant_id),
            "remote_path": row.remote_path,
        })
    raise ValueError(f"不支持的部署驱动: {driver}")
