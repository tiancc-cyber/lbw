"""只用于首次部署。输出文件只写一次，升级不能换掉凭据加密密钥。"""
import base64
import os
from pathlib import Path
import secrets
import sys

if len(sys.argv) != 2:
    raise SystemExit("请指定新配置文件的绝对路径")
target = Path(sys.argv[1])
if not target.is_absolute() or target.exists():
    raise SystemExit("拒绝覆盖现有文件或写入相对路径")
with open(target, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
    out.write(f"""APP_ENV=production
DEBUG=false
JWT_SECRET={secrets.token_urlsafe(48)}
CREDENTIAL_ENCRYPTION_KEY={base64.urlsafe_b64encode(os.urandom(32)).decode()}
ACCESS_TOKEN_EXPIRE_MINUTES=480
DATABASE_URL=sqlite:////var/lib/content-ops/content_ops.db
STORAGE_DRIVER=local
STORAGE_LOCAL_DIR=/var/lib/content-ops/storage
NEWS_ARCHIVE_DIR=/var/lib/content-ops/archive
SITE_SOURCE_DIR=/var/lib/content-ops/sites
DEPLOY_DRIVER=local
DEPLOY_LOCAL_DIR=/var/lib/content-ops/preview
FTPS_HOSTS=
SOCIAL_UPLOAD_ROOT=/opt/content-ops/social-auto-upload
PLAYWRIGHT_BROWSERS_PATH=/var/lib/content-ops/browsers
DOUYIN_LOGIN_HEADLESS=1
DOUYIN_PUBLISH_HEADLESS=1
TENCENT_LOGIN_HEADLESS=1
TOUTIAO_LOGIN_HEADLESS=1
TOUTIAO_PUBLISH_HEADLESS=1
""")
print("已生成新的生产配置。请单独加密备份，升级时不要重新生成。")
