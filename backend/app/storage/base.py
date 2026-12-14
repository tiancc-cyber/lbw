"""对象存储抽象。业务代码只依赖此接口。"""
from __future__ import annotations

from typing import Protocol


class Storage(Protocol):
    def save(self, key: str, data: bytes) -> str: ...

    def read(self, key: str) -> bytes: ...

    def list(self, prefix: str = "") -> list[str]: ...

    def url(self, key: str) -> str: ...
