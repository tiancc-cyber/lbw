"""部署目标工厂。"""
from __future__ import annotations

from functools import lru_cache

from ..config import settings
from .base import DeployTarget
from .local import LocalDeployTarget


@lru_cache
def get_deploy_target() -> DeployTarget:
    if settings.deploy_driver == "ftp":
        from .ftp import FtpDeployTarget

        return FtpDeployTarget()
    if settings.deploy_driver == "local":
        return LocalDeployTarget()
    raise RuntimeError(f"未知 DEPLOY_DRIVER: {settings.deploy_driver}")
