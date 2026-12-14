# 后端开发说明

## 本机启动

本机未安装 Docker 与 MySQL，默认使用 SQLite + LocalStorage + LocalDeployTarget，无需外部服务。

```bash
python -m pip install -e '.[dev]'
# 首次启动时创建本机 .env，不覆盖已有配置
python -c 'import pathlib, secrets, base64; f=pathlib.Path(".env.example").read_text().replace("JWT_SECRET=", "JWT_SECRET="+secrets.token_urlsafe(48)).replace("CHANGE_ME_BASE64_32_BYTES",base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); open(".env","x").write(f)'
python -m tools.seed
python -m uvicorn app.main:app --reload --port 8000
```

本地演示数据仅供开发，运行 `python -m tools.seed` 时自行输入初始密码。生产环境使用独立数据库和专用初始化工具。

## 测试

```bash
python -m pytest -q
```

`tests/test_tenant.py` 验证跨租户查询为空与凭据不能被别的租户解密；
`tests/test_render.py` 验证卡片与 JSON-LD 数量一致；
`tests/test_smoke.py` 跑通登录 → 建资讯 → 发布 → `data/deploy-preview/site/` 三处页面更新。

## 关键目录

- `app/templates/generic-news/` — 从陇八味官网提取的模板骨架，由 `tools/build_templates.py` 生成
- `data/content_ops.db` — 本机 SQLite 库
- `data/deploy-preview/site/` — 本机部署预览包（列表页、详情页、首页）
- `app/services/renderer.py` — 全量重渲染核心

## 生产切换

`.env` 改 `DATABASE_URL` 为 MySQL、`STORAGE_DRIVER=minio`、`DEPLOY_DRIVER=ftp`，并替换 `JWT_SECRET`、`CREDENTIAL_ENCRYPTION_KEY`。表结构用 `alembic upgrade head` 迁移。

### 官网资讯上线与下架

1. 由平台管理员进入客户系统，在「官网配置」中为每个租户分配独立的官网文件根目录。部署服务器需要持久化一份可读写的官网工作副本，包含首页、资讯列表、详情、图片、样式和站点地图。切换环境时一并迁移数据库、工作副本、上传资源和 `NEWS_ARCHIVE_DIR`，保持原租户 ID、资讯 ID 和 slug。归档目录应位于公开站点及静态资源目录之外。
2. 将 FTP 目标目录设为实际包含 `index.html` 和 `news/` 的站点根目录。FTP 目标目录为空或为 `/` 时优先沿用「部署目标路径」。若站点就在 FTP 根目录，两处均填 `/`。账号需能列目录、读取、上传、重命名和删除文件。首次切换前先同步现有官网基线，日常发布只增量更新资讯相关文件。
3. 发布时同步详情、图片、首页最新三条、资讯列表、JSON-LD 和站点地图。下架时将原文归档到后台，移除官网工作副本和 FTP 站点的公开详情文件及所有资讯入口。重新上架按原 URL 恢复最新归档。每次 FTP 同步还会清理该租户已下架的历史详情。
4. 系统回读远端文件校验内容，并核对下架文件已移除。校验失败时尝试恢复原文件并报告失败。上线验收还需通过正式域名检查首页、资讯列表和站点地图，下架旧链接应返回 404 或 410。使用 CDN 时同步刷新相关 URL 并从公网复查。

抖音图文发布还需配置 `SOCIAL_UPLOAD_ROOT`（外部 `social-auto-upload` 目录）、可选 `SOCIAL_UPLOAD_CMD`（`sau` 可执行文件路径），以及 `SOCIAL_UPLOAD_TIMEOUT` / `SOCIAL_CHECK_TIMEOUT`。租户负责人、管理员和编辑可在本租户配置和分发。详见根 README。


## 今日头条图文

在「平台配置 → 今日头条」添加账号，用今日头条 App 扫码确认。支持在「一键分发」选择多个头条号，提交图文文章。视频、微头条和定时发布尚未接入。分发时保留正文内的图片顺序，其他配图添加到末尾。请使用编辑器上传本公司的图片，外部图片链接需要重新上传。

部署时一并保留后端的 `tools/toutiao.py` 与分发工具的 Python 环境、Patchright 和 Chromium。带图文章使用 Pandoc 的沙箱模式生成临时 DOCX，部署机需要将 Pandoc 放在服务进程的 PATH 中。默认无头运行，本机调试可以设置 `TOUTIAO_LOGIN_HEADLESS=0` 或 `TOUTIAO_PUBLISH_HEADLESS=0`。

在后端目录可用以下命令检查本地表单、图文转换和提交状态。测试不会使用真实账号。

```bash
../../social-auto-upload/.venv/bin/python tools/test_toutiao_offline.py
```

发布前请确认账号归属及内容。已有草稿、缺少封面、要求本人验证或声明时，适配器会停止。若未收到明确回执，先到头条号「作品管理 → 文章」核对记录，再决定是否重试。
