"""MinIO / S3 兼容存储实现（生产）。"""
from __future__ import annotations

from minio import Minio

from ..config import settings
from .base import Storage


class MinIOS3Storage:
    def __init__(self) -> None:
        self.client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )
        self.bucket = settings.minio_bucket
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    def save(self, key: str, data: bytes) -> str:
        from io import BytesIO

        self.client.put_object(self.bucket, key, BytesIO(data), len(data))
        return key

    def read(self, key: str) -> bytes:
        response = self.client.get_object(self.bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def list(self, prefix: str = "") -> list[str]:
        return [obj.object_name for obj in self.client.list_objects(self.bucket, prefix=prefix, recursive=True)]

    def url(self, key: str) -> str:
        # 浏览器通过同源接口读取，桶保持私有。
        return f"/files/{key}"
