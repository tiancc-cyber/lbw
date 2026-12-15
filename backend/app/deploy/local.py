"""本机部署目标：输出到 deploy-preview，先传临时目录再原子切换。"""
from __future__ import annotations

import errno
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from ..config import settings
from .base import DeployTarget


def _replace(source: Path, dest: Path):
    """Docker 单独挂载官网时，临时目录和目标可能在不同文件系统。"""
    try:
        source.replace(dest)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".news-") as tmp:
            staged = Path(tmp) / "page"
            shutil.copy2(source, staged)
            staged.replace(dest)


class LocalDeployTarget:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or settings.path(settings.deploy_local_dir)
        self.root.mkdir(parents=True, exist_ok=True)

    def deploy(self, package_dir: Path, remote_path: str, credential: dict | None = None) -> int:
        target = self.root / remote_path.strip("/")
        target.mkdir(parents=True, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
        staging = target.parent / f".{target.name}.staging-{stamp}"
        backup = target.parent / f".{target.name}.backup-{stamp}"

        if staging.exists():
            shutil.rmtree(staging)
        shutil.copytree(package_dir, staging)
        file_count = sum(1 for p in staging.rglob("*") if p.is_file())

        if target.exists():
            if backup.exists():
                shutil.rmtree(backup)
            target.rename(backup)
        staging.rename(target)
        if backup.exists():
            shutil.rmtree(backup)
        return file_count

    def patch(
        self,
        remote_path: str,
        files: dict[str, bytes],
        remove: list[str],
        credential: dict | None = None,
    ) -> int:
        with self.staged_patch(remote_path, files, remove) as count:
            return count

    @contextmanager
    def staged_patch(self, remote_path: str, files: dict[str, bytes], remove: list[str]):
        """保留回滚副本直到外部部署和状态更新完成。"""
        target = (self.root / remote_path.strip("/")).resolve()
        if not target.is_relative_to(self.root.resolve()):
            raise ValueError("部署目录越界")
        target.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".news-") as stage:
            staged = Path(stage)
            previous = {}
            for rel in [*files, *remove]:
                dest = target / rel
                if not dest.resolve().is_relative_to(target) or dest.is_symlink():
                    raise ValueError("部署文件路径越界")
                if dest.exists() and not dest.is_file():
                    raise ValueError(f"目标路径不是文件：{rel}")
                if rel in files:
                    temp = staged / "new" / rel
                    temp.parent.mkdir(parents=True, exist_ok=True)
                    temp.write_bytes(files[rel])
            try:
                for rel in [*files, *remove]:
                    dest = target / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if dest.exists():
                        backup = staged / "old" / rel
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(dest, backup)
                        previous[dest] = backup
                    elif rel in files:
                        previous[dest] = None
                    if rel in files:
                        _replace(staged / "new" / rel, dest)
                    else:
                        dest.unlink(missing_ok=True)
                yield len(previous)
            except Exception:
                for dest, backup in reversed(previous.items()):
                    if backup:
                        _replace(backup, dest)
                    else:
                        dest.unlink(missing_ok=True)
                raise
