"""本机存储实现：写入本地目录，用于无 MinIO 的开发环境。"""
from __future__ import annotations

from pathlib import Path

from ..config import settings
from .base import Storage


class LocalStorage:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or settings.path(settings.storage_local_dir)
        self.root.mkdir(parents=True, exist_ok=True)

    def _full(self, key: str) -> Path:
        target = (self.root / key).resolve()
        if not target.is_relative_to(self.root.resolve()):
            raise ValueError("非法存储 key")
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def save(self, key: str, data: bytes) -> str:
        self._full(key).write_bytes(data)
        return key

    def read(self, key: str) -> bytes:
        return self._full(key).read_bytes()

    def list(self, prefix: str = "") -> list[str]:
        base = self._full(prefix) if prefix else self.root
        if not base.exists():
            return []
        return [str(p.relative_to(self.root)).replace("\\", "/") for p in base.rglob("*") if p.is_file()]

    def url(self, key: str) -> str:
        return f"/files/{key}"
