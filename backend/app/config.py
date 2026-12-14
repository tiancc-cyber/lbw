"""应用配置：全部从环境变量 / .env 读取。"""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "内容运营平台"
    app_env: Literal["development", "test", "production"] = "development"
    debug: bool = False
    jwt_secret: str = "dev-only-secret-change-me-20261201"
    access_token_expire_minutes: int = 1440

    database_url: str = "sqlite:///./data/content_ops.db"
    credential_encryption_key: str = ""

    storage_driver: str = "local"
    storage_local_dir: str = "./data/storage"
    minio_endpoint: str = "127.0.0.1:9000"
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "content-ops"
    minio_secure: bool = False

    deploy_driver: Literal["local", "ftp"] = "local"
    ftps_hosts: str = ""
    deploy_local_dir: str = "./data/deploy-preview"
    news_archive_dir: str = "./data/news-archive"
    # 资讯同步使用租户配置的 source_path，本地及 FTP 部署均需可写的官网工作副本。
    site_source_dir: str = "../../陇八味官网-新版/陇八味官网-新版"

    # 外部 social-auto-upload 工具：抖音图文走它的 sau CLI（浏览器自动化）
    social_upload_root: str = "../../social-auto-upload"
    social_upload_cmd: str = ""  # 留空时自动找 <root>/.venv/Scripts|bin/sau，再回退 PATH 里的 sau
    social_upload_timeout: int = 900  # 图文发布超时（秒）
    social_check_timeout: int = 180  # cookie 校验超时（秒）

    @property
    def production(self) -> bool:
        return self.app_env == "production"

    def validate_production(self) -> None:
        if not self.production:
            return
        if self.debug:
            raise RuntimeError("生产环境必须关闭 DEBUG")
        if (len(self.jwt_secret) < 32 or len(set(self.jwt_secret)) < 12 or
                self.jwt_secret == type(self).model_fields["jwt_secret"].default):
            raise RuntimeError("生产环境必须单独生成 JWT_SECRET")
        if self.credential_encryption_key == self.jwt_secret or len(set(self.credential_key_bytes)) < 12:
            raise RuntimeError("请单独生成随机的 CREDENTIAL_ENCRYPTION_KEY")
        if not 1 <= self.access_token_expire_minutes <= 1440:
            raise RuntimeError("生产环境登录时长须在 1 到 1440 分钟内")
        if self.deploy_driver == "ftp" and not self.ftps_hosts.strip():
            raise RuntimeError("生产环境请在 FTPS_HOSTS 指定允许的远端站点")
        if self.storage_driver not in ("local", "minio"):
            raise RuntimeError("STORAGE_DRIVER 配置无效")
        if self.database_url.startswith("sqlite:") and not self.database_url.startswith("sqlite:////"):
            raise RuntimeError("生产 SQLite 必须使用绝对路径，不能使用开发数据库")
        paths = [Path(value) for value in (self.storage_local_dir, self.news_archive_dir,
                                            self.site_source_dir, self.deploy_local_dir)]
        if any(not p.is_absolute() for p in paths):
            raise RuntimeError("生产环境的素材、归档、官网与部署目录必须使用绝对路径")
        for i, path in enumerate(paths):
            for other in paths[:i]:
                if path.resolve().is_relative_to(other.resolve()) or other.resolve().is_relative_to(path.resolve()):
                    raise RuntimeError("素材、归档、官网与部署目录不能重叠")

    @field_validator("jwt_secret")
    @classmethod
    def _warn_default_secret(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("请设置 JWT_SECRET")
        if v == "dev-only-secret-change-me-20261201":
            import warnings
            warnings.warn("JWT_SECRET 仍是开发默认值，生产必须修改", stacklevel=2)
        return v

    @property
    def resolved_database_url(self) -> str:
        url = self.database_url
        if url.startswith("sqlite:///./"):
            rel = url[len("sqlite:///./"):]
            return f"sqlite:///{BASE_DIR / rel}"
        return url

    @property
    def credential_key_bytes(self) -> bytes:
        if not self.credential_encryption_key:
            raise RuntimeError("未配置 CREDENTIAL_ENCRYPTION_KEY，FTP 凭据无法加解密")
        try:
            key = base64.urlsafe_b64decode(self.credential_encryption_key.encode())
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("CREDENTIAL_ENCRYPTION_KEY 不是合法 base64") from exc
        if len(key) != 32:
            raise RuntimeError("CREDENTIAL_ENCRYPTION_KEY 解码后必须是 32 字节")
        return key

    def path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else BASE_DIR / p


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
settings.validate_production()
