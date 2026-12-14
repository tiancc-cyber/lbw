# 内容运营平台服务器部署与验收

适用场景为 Ubuntu 24.04、Python 3.12、单机单进程、独立管理域名和已有 HTTPS 证书。首次部署使用全新 SQLite 数据库，文件和归档持久化到 /var/lib/content-ops。账号扫码、发布验证和调度器使用进程内状态，当前只启动一个 Uvicorn worker。

## 1. 生成并上传发布包

已有 content-ops.tar.gz 和对应 .sha256 时直接上传这两个文件。切勿把本地工作区、整目录 ZIP、.env、浏览器目录或 SQLite 文件直接放到网站目录。需要从 Git 重新构建时，在仓库根目录执行以下命令。构建机使用 Node.js 20 和 Python 3.12，打包工具会从固定版本提取分发组件源码，优先读取同级 social-auto-upload 仓库，缺少时临时克隆。

```bash
cd frontend
npm ci
npm run build
cd ..
python3 deploy/package.py
scp releases/content-ops.tar.gz* 运维用户@服务器地址:~/
```

包内自带已构建前端、后端、分发组件源码和部署模板。需要联网安装 Python 依赖、浏览器和系统软件。演示账号、测试租户、官网工作副本、已上传文件、登录态和历史分发记录不会自动带入。

## 2. 准备干净的服务器

在上传目录执行。若已有 /opt/content-ops 或 /etc/content-ops.env，按末尾的升级说明处理，勿重复初始化。请先将 ops.example.com 替换为自己的管理域名，配置 DNS 和证书。公网仅开放必要的管理入口和 80、443，限制 SSH 来源，不开放 8000、5173、数据库或对象存储端口。

```bash
set -eu
sha256sum -c content-ops.tar.gz.sha256
test ! -e /opt/content-ops
test ! -e /etc/content-ops.env
sudo apt-get update
sudo apt-get install -y python3.12-venv nginx pandoc fonts-noto-cjk libgl1 libglib2.0-0t64
sudo useradd --system --user-group --home-dir /var/lib/content-ops --shell /usr/sbin/nologin contentops
sudo install -d -m 700 -o contentops -g contentops /var/lib/content-ops
sudo install -d -m 700 -o contentops -g contentops /var/lib/content-ops/{storage,archive,sites,preview,browsers}
sudo tar --no-same-owner -xzf content-ops.tar.gz -C /opt
cd /opt/content-ops
sudo chown -R contentops:contentops backend social-auto-upload
sudo install -d -m 700 -o contentops -g contentops venv social-auto-upload/{cookies,logs}
sudo -Hu contentops python3.12 -m venv venv
sudo -Hu contentops venv/bin/python -m pip install -e ./backend
sudo -Hu contentops python3.12 -m venv social-auto-upload/.venv
sudo -Hu contentops social-auto-upload/.venv/bin/python -m pip install -e ./social-auto-upload
sudo social-auto-upload/.venv/bin/patchright install-deps chromium
sudo -Hu contentops env PLAYWRIGHT_BROWSERS_PATH=/var/lib/content-ops/browsers social-auto-upload/.venv/bin/patchright install chromium
sudo python3 deploy/new_env.py /etc/content-ops.env
sudo chown root:contentops /etc/content-ops.env
sudo chmod 640 /etc/content-ops.env
sudo -Hu contentops sh deploy/manage.sh init
sudo -Hu contentops sh deploy/manage.sh check
```

在 Bash 下执行。初始化时在终端输入正式租户名、新超管账号和长密码。不要运行 tools.seed。密钥文件由 root 管理，使用简单的 KEY=value 格式，不要写 shell 命令。单独加密备份 CREDENTIAL_ENCRYPTION_KEY，丢失后无法读取已有平台凭据。测试库不随包迁移。首次接入正式账号请重新授权。若需保留旧业务数据，先离线备份数据库、素材、归档、官网工作副本和原加密密钥，单独规划按租户迁移并验证归属，不能把演示账号直接开放到公网。

## 3. 启动服务和反向代理

下列命令假设证书位于 /etc/letsencrypt/live/你的域名/，否则先修改模板里的证书路径。不要用管理域名覆盖官网的 Nginx 站点。为多个后台部署时，避免重复定义同名日志格式和限流区域。

```bash
cd /opt/content-ops
sudo install -m 644 deploy/content-ops.service /etc/systemd/system/content-ops.service
sudo systemctl daemon-reload
sudo systemctl enable --now content-ops
curl -fsS http://127.0.0.1:8000/health
DOMAIN=ops.example.com
sed "s/ops.example.com/$DOMAIN/g" deploy/content-ops.nginx.conf | sudo tee /etc/nginx/conf.d/content-ops.conf >/dev/null
sudo nginx -t
sudo systemctl reload nginx
curl -fsS "https://$DOMAIN/health"
```

服务启动失败时查看 sudo journalctl -u content-ops -n 100 --no-pager。模板把 /api/ 和 /files/ 交给后端鉴权，禁止额外 alias 直接暴露数据目录。保留单进程、HTTPS 转发头、登录限流、110 MB 请求体上限和不记录查询参数的日志格式。MinIO 需保持桶私有。生产模式禁用自动接口文档和本地跨域开发配置。

## 4. 接入官网和发布平台

1. 每个正式租户准备独立、可写的官网副本，例如 /var/lib/content-ops/sites/lbw。包括 index.html、news/index.html、文章详情、图片、css/style.css、JS 和站点地图。不要让管理站点直接托管该私有目录。先用预发布副本验收。
2. 超管进入客户系统，在官网配置填写站点路径、域名、品牌和联系方式，导入官网资讯并核对数量。未绑定站点时可以存草稿和多平台分发。默认 local 模式修改工作副本和本机预览目录，只有官网确实读取该站点文件时才会对外生效。
3. 远程官网若支持显式 FTPS，修改 /etc/content-ops.env 中的 DEPLOY_DRIVER=ftp 和 FTPS_HOSTS=ftp.example.com:21，重启服务。多个主机用英文逗号分隔。后台中填写匹配的主机、实际端口、用户名、密码和目录。生产要求可信服务器证书及加密数据通道。每个租户使用仅能访问自己目录的凭据。当前未实现 SFTP，不能用 SSH 端口替代 FTPS。首次操作前先备份远程站点。
4. 发布前向公众号配置服务器出口 IP 白名单，录入正式 AppID 和 AppSecret。抖音、视频号、小红书和头条在正式租户内分别扫码。若登录需要人工确认或图形会话，请使用受控的图形环境进行授权。无头浏览器能启动并不代表真实平台一定允许登录或发布。
5. 先建立只读账号和编辑账号验权。用预发布站点测试新建、发布、下架、原链接失效、恢复，检查列表、首页、详情与 sitemap。外部分发先验收不提交的草稿和目标，获得运营授权后再进行真实小范围发布并核对回执。没有明确回执时不要重复投递。
6. 用未登录浏览器确认管理站点没有演示密码，/docs、/openapi.json、/api/auth/bootstrap 均返回 404，/files/covers/1/test.png 返回 401。检查 /health 返回 ok，上传图片和预览正常。最后核对租户之间看不到彼此账号、素材和结果。

## 5. 备份、升级和回滚

先停止新分发并等待扫码、发布、部署任务完成，再停止服务。为 SQLite 使用一致性备份，停机时可完整备份数据库及关联文件。备份 /var/lib/content-ops、/etc/content-ops.env 和当前程序目录，验证可恢复。备份文件不放到 Web 根目录或 Git。保留原路径和原密钥，在新的程序目录安装依赖，重新执行 check。不要重复执行 new_env.py 和 init。数据库结构升级先在副本演练。失败时停止新服务，恢复同一版本的程序、配置、数据和官网文件，再启动核验。真实外部平台已经接收的内容不会随数据库回滚自动撤销。

参考 [FastAPI 反向代理配置](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)、[Nginx 请求限流](https://nginx.org/en/docs/http/ngx_http_limit_req_module.html)、[Python FTPS](https://docs.python.org/3/library/ftplib.html#ftplib.FTP_TLS) 和 [SQLite 备份](https://www.sqlite.org/backup.html)。
