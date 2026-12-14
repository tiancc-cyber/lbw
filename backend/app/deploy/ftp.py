"""FTP 部署目标：临时目录上传 + 原子切换，失败保留上一版。"""
from __future__ import annotations

import hashlib
import io
import posixpath
import ssl
from contextlib import suppress
from uuid import uuid4
from datetime import datetime
from ftplib import FTP, FTP_TLS, error_perm
from pathlib import Path

from .base import DeployTarget
from ..config import settings


def connect_ftp(credential: dict) -> FTP:
    host = credential["host"].strip().lower()
    port = int(credential.get("port", 21))
    if settings.production:
        allowed = {x.strip().lower() for x in settings.ftps_hosts.split(",")}
        if not host or f"{host}:{port}" not in allowed:
            raise ValueError("目标地址未列入 FTPS_HOSTS，请联系平台管理员")
        ftp = FTP_TLS(context=ssl.create_default_context())
    else:
        ftp = FTP()
    try:
        ftp.connect(host, port, timeout=30)
        ftp.login(credential["username"], credential["password"])
        if settings.production:
            ftp.prot_p()
        return ftp
    except Exception:
        ftp.close()
        raise


class FtpDeployTarget:
    def deploy(self, package_dir: Path, remote_path: str, credential: dict | None = None) -> int:
        if not credential:
            raise RuntimeError("FTP 部署缺少凭据")
        ftp = connect_ftp(credential)
        base = posixpath.normpath(remote_path or "/")
        stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
        staging = posixpath.join(base, f".staging-{stamp}")
        backup = posixpath.join(base, f".backup-{stamp}")

        try:
            self._mkdir_p(ftp, staging)
            count = 0
            for path in sorted(package_dir.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(package_dir).as_posix()
                dest = posixpath.join(staging, rel)
                self._mkdir_p(ftp, posixpath.dirname(dest))
                with path.open("rb") as fh:
                    ftp.storbinary(f"STOR {dest}", fh)
                count += 1

            self._rmtree(ftp, backup)
            if self._exists(ftp, base):
                ftp.rename(base, backup)
            ftp.rename(staging, base)
            self._rmtree(ftp, backup)
            return count
        except Exception:
            self._rmtree(ftp, staging)
            raise
        finally:
            try:
                ftp.quit()
            except Exception:  # noqa: BLE001
                ftp.close()

    def patch(
        self,
        remote_path: str,
        files: dict[str, bytes],
        remove: list[str],
        credential: dict | None = None,
    ) -> int:
        """只覆盖/删除指定文件，不做整站备份切换。"""
        if not credential:
            raise RuntimeError("FTP 增量更新缺少凭据")
        ftp = connect_ftp(credential)
        stamp = uuid4().hex
        staged: dict[str, str] = {}
        backups: dict[str, str] = {}
        installed: list[str] = []
        try:
            base = posixpath.normpath(posixpath.join(ftp.pwd(), remote_path or "/"))
            paths = {posixpath.join(base, rel) for rel in remove}
            # 某些文章已在其他环境下架，当前目录可能仍有残留。
            removed = paths.intersection(self._listed_paths(ftp, paths))
            for rel, data in files.items():
                dest = posixpath.join(base, rel)
                self._mkdir_p(ftp, posixpath.dirname(dest))
                staged[dest] = f"{dest}.{stamp}.new"
                self._upload_bytes(ftp, staged[dest], data)
            # 先备份待下架详情，再切换索引。权限或连接错误必须向调用方报告。
            for dest in [*sorted(removed), *staged]:
                backup = f"{dest}.{stamp}.bak"
                try:
                    ftp.rename(dest, backup)
                except error_perm as exc:
                    if not str(exc).startswith("550"):
                        raise
                    entries = ftp.nlst(posixpath.dirname(dest))
                    if any(posixpath.basename(entry) == posixpath.basename(dest) for entry in entries):
                        raise
                else:
                    backups[dest] = backup
                if dest in staged:
                    ftp.rename(staged[dest], dest)
                    installed.append(dest)
            # 备份仍在时回读校验，发现误写或残留即可回滚。
            for rel, expected in files.items():
                digest = hashlib.sha256()
                ftp.retrbinary(f"RETR {posixpath.join(base, rel)}", digest.update)
                if digest.digest() != hashlib.sha256(expected).digest():
                    raise RuntimeError(f"FTP 文件校验失败：{rel}")
            if paths.intersection(self._listed_paths(ftp, paths)):
                raise RuntimeError("FTP 下架校验失败，详情文件仍可访问")
            for backup in backups.values():
                with suppress(Exception):
                    ftp.delete(backup)
            return len(installed) + sum(posixpath.join(base, rel) in backups for rel in remove)
        except Exception:
            for dest in reversed(installed):
                with suppress(Exception):
                    ftp.delete(dest)
            for dest, backup in backups.items():
                with suppress(Exception):
                    ftp.rename(backup, dest)
            raise
        finally:
            for dest, temp in staged.items():
                if dest not in installed:
                    with suppress(Exception):
                        ftp.delete(temp)
            try:
                ftp.quit()
            except Exception:  # noqa: BLE001
                ftp.close()

    @staticmethod
    def _listed_paths(ftp: FTP, paths: set[str]) -> set[str]:
        return {
            posixpath.join(folder, posixpath.basename(entry))
            for folder in {posixpath.dirname(path) for path in paths}
            for entry in ftp.nlst(folder)
        }

    @staticmethod
    def _exists(ftp: FTP, path: str) -> bool:
        parent, name = posixpath.split(path.rstrip("/"))
        try:
            ftp.cwd(parent or "/")
            return name in ftp.nlst()
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _mkdir_p(ftp: FTP, path: str) -> None:
        parts = [p for p in path.split("/") if p]
        current = ""
        for part in parts:
            current = f"{current}/{part}" if current else f"/{part}"
            try:
                ftp.cwd(current)
            except Exception:  # noqa: BLE001
                ftp.mkd(current)

    @staticmethod
    def _rmtree(ftp: FTP, path: str) -> None:
        if not FtpDeployTarget._exists(ftp, path):
            return
        entries = ftp.nlst(path)
        for entry in entries:
            if entry in (path, ".", ".."):
                continue
            try:
                ftp.delete(entry)
            except Exception:  # noqa: BLE001
                FtpDeployTarget._rmtree(ftp, entry)
        ftp.rmd(path)

    @staticmethod
    def _upload_bytes(ftp: FTP, path: str, data: bytes) -> None:
        ftp.storbinary(f"STOR {path}", io.BytesIO(data))
