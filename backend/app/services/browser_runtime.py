"""登录、检查、分发和离线诊断共用浏览器运行环境。"""
import os


def browser_env() -> dict[str, str]:
    # Patchright 自带 Node。桌面应用的 Node 启动选项和预加载模块不适用于它。
    # 不改父进程环境，保留浏览器缓存路径、代理、证书及图形会话等部署配置。
    env = os.environ.copy()
    for key in ("NODE_OPTIONS", "NODE_PATH", "ELECTRON_RUN_AS_NODE"):
        env.pop(key, None)
    for key in ("JWT_SECRET", "CREDENTIAL_ENCRYPTION_KEY", "DATABASE_URL",
                "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY"):
        env.pop(key, None)
    return env
