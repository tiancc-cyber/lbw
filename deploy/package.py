"""从白名单打包，外部分发组件取固定版本的 Git 对象，绝不复制工作树或运行数据。"""
from pathlib import Path
import argparse
import hashlib
import io
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SAU_REV = "ea113097bd14956975129f0008ecccd221d02218"
SAU_URL = "https://github.com/dreammis/social-auto-upload.git"
TOOLS = ("production", "channels_login", "channels_note", "channels_schedule", "douyin_login",
         "toutiao", "verified_publish", "check_distribution", "test_toutiao_offline")


def put(out, name, data):
    entry = tarfile.TarInfo("content-ops/" + name)
    entry.size = len(data)
    entry.mode = 0o644
    out.addfile(entry, io.BytesIO(data))


def add(out, source, dest=None):
    if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
        raise ValueError("拒绝打包链接或外部路径")
    put(out, dest or source.relative_to(ROOT).as_posix(), source.read_bytes())


def build(sau, target):
    web = ROOT / "frontend/dist"
    if not (web / "index.html").is_file() or not (web / "vditor/dist/index.min.js").is_file():
        raise SystemExit("请先在 frontend 执行 npm ci 和 npm run build")
    vendor = subprocess.check_output(["git", "-C", str(sau), "archive", SAU_REV, "conf.example.py",
                                      "LICENSE", "pyproject.toml", "sau_cli.py", "sau_commands",
                                      "utils", "uploader", "myUtils"])
    with tarfile.open(target, "w:gz") as out:
        for path in sorted((ROOT / "backend/app").rglob("*")):
            if path.suffix in {".py", ".html"}:
                add(out, path)
        add(out, ROOT / "backend/pyproject.toml")
        for name in TOOLS:
            add(out, ROOT / f"backend/tools/{name}.py")
        for name in ("content-ops.service", "content-ops.nginx.conf", "new_env.py", "README.md", "manage.sh"):
            add(out, ROOT / "deploy" / name)
        for path in sorted(web.rglob("*")):
            rel = path.relative_to(web)
            if path.is_file() and not path.name.startswith(".") and (str(rel) == "index.html" or rel.parts[0] in {"assets","vditor"}):
                add(out, path, "web/" + rel.as_posix())
        with tarfile.open(fileobj=io.BytesIO(vendor)) as source:
            for f in source:
                if not f.isfile() or (not f.name.endswith((".py", ".js", ".mjs", ".toml", ".json", "LICENSE", "NOTICE.md"))):
                    continue
                data = source.extractfile(f).read()
                name = f.name
                if name == "conf.example.py":
                    name = "conf.py"
                    data = data.replace(b"DEBUG_MODE = True", b"DEBUG_MODE = False")
                put(out, "social-auto-upload/" + name, data)
        put(out, "social-auto-upload/README.md", (SAU_URL + " @ " + SAU_REV + "\n").encode())
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_name(target.name + ".sha256").write_text(f"{digest}  {target.name}\n")
    print(target, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sau", type=Path, default=ROOT.parent / "social-auto-upload")
    args = parser.parse_args()
    dest = ROOT / "releases"
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        source = args.sau
        if not (source / ".git").exists():
            source = Path(tmp) / "sau"
            subprocess.run(["git", "clone", "--no-checkout", SAU_URL, str(source)], check=True)
        build(source, dest / "content-ops.tar.gz")
