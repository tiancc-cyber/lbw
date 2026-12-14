"""部署目标抽象：生成层只产出静态包，部署层负责送达。"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol


class DeployTarget(Protocol):
    def deploy(
        self,
        package_dir: Path,
        remote_path: str,
        credential: dict | None = None,
    ) -> int:
        """整站原子替换，返回本次上传的文件数。"""
        ...

    def patch(
        self,
        remote_path: str,
        files: dict[str, bytes],
        remove: list[str],
        credential: dict | None = None,
    ) -> int:
        """增量更新：files 为 {相对路径: 内容}，remove 为要删除的相对路径。

        下架等小改动走这里，只动指定文件，不整站替换。返回变更文件数。
        """
        ...
