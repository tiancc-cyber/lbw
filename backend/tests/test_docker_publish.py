import errno
from pathlib import Path

import pytest

from app.deploy.local import LocalDeployTarget


def test_mount_boundary_and_rollback(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    page = site / "index.html"
    page.write_bytes(b"old")
    replace = Path.replace

    def crossing(source, dest):
        if not source.is_relative_to(site):
            raise OSError(errno.EXDEV, "cross-device")
        return replace(source, dest)

    monkeypatch.setattr(Path, "replace", crossing)
    with pytest.raises(RuntimeError):
        with LocalDeployTarget(tmp_path).staged_patch("site", {"index.html": b"new"}, []):
            assert page.read_bytes() == b"new"
            raise RuntimeError("rollback")
    assert page.read_bytes() == b"old"
    assert list(site.iterdir()) == [page]
