"""运行一次，在项目目录下生成新库凭据和工作目录。"""
from pathlib import Path
import os
import secrets
import subprocess
import sys

os.environ["PYTHONIOENCODING"] = "utf-8"
os.umask(0o077)
os.chdir(Path(__file__).resolve().parent)
if os.getuid() == 0:
    sys.exit("用 lbwdeploy 运行，不能用 root")
if any(Path(p).exists() for p in (".env", "api.env", "data/mysql", "data/ops")):
    sys.exit("已有配置或数据，禁止重新初始化")
db_password = secrets.token_hex(32)
api = Path("api.env").resolve()
subprocess.run([sys.executable, "app/deploy/new_env.py", str(api)], check=True)
config = api.read_text().replace("sqlite:////var/lib/content-ops/content_ops.db",
        "mysql+pymysql://lbw_app:" + db_password + "@mysql:3306/lbw_ops?charset=utf8mb4")
if "@mysql:3306/lbw_ops" not in config:
    sys.exit("数据库配置生成失败")
api.write_text(config.replace("/var/lib/content-ops/browsers", "/opt/browsers"))
with open(".env", "x") as out:
    out.write(f"APP_UID={os.getuid()}\nAPP_GID={os.getgid()}\nDB_PASS={db_password}\nDB_ROOT={secrets.token_hex(32)}\n")
for name in ("mysql", "ops/storage", "ops/archive", "ops/sites", "ops/preview", "logs", "cookies"):
    Path("data", name).mkdir(parents=True, exist_ok=True)
Path("backups").mkdir(exist_ok=True)
