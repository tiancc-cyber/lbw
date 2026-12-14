"""存储工厂。"""
from __future__ import annotations

from functools import lru_cache

from ..config import settings
from .base import Storage
from .local import LocalStorage


@lru_cache
def get_storage() -> Storage:
    if settings.storage_driver == "minio":
        from .minio import MinIOS3Storage

        return MinIOS3Storage()
    if settings.storage_driver == "local":
        return LocalStorage()
    raise RuntimeError(f"未知 STORAGE_DRIVER: {settings.storage_driver}")
