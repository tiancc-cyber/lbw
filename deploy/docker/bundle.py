"""将已编译的发布包与部署配置打包，显式过滤私有文件。"""
from pathlib import Path
import hashlib
import tarfile
import tempfile

here = Path(__file__).resolve().parent
releases = here.parents[1] / "releases"
out = releases / "lbw-docker.tar.gz"
with tempfile.TemporaryDirectory() as temp, tarfile.open(out, "w:gz") as tar:
    with tarfile.open(releases / "content-ops.tar.gz") as source:
        source.extractall(temp, filter="data")
    app = Path(temp) / "content-ops"
    for path in ("backend", "web", "social-auto-upload", "deploy/new_env.py"):
        tar.add(app / path, "app/" + path)
    tar.add(here / "Dockerfile", "app/Dockerfile")
    for name in ("compose.yaml", "web.conf", "live.yaml", "ops.dstx-lbw.com.conf", "prepare.py", "README.md"):
        tar.add(here / name, name)
digest = hashlib.sha256(out.read_bytes()).hexdigest()
out.with_name(out.name + ".sha256").write_text(f"{digest}  {out.name}\n")
print(out, digest)
