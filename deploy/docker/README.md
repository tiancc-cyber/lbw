# 陇八味 Docker 部署

构建机在项目根目录运行前端生产构建、python3 deploy/package.py 和 python3 deploy/docker/bundle.py。使用 Python 3.12。上传 releases/lbw-docker.tar.gz 及同名 .sha256 文件到 /home/project/lbw-ops。服务器需支持 Docker Engine、Compose v2，部署用户有运行权限。使用宿主机 Nginx。下列命令用于全新环境，不覆盖旧项目。

## 初始化与隔离验收

以 lbwdeploy 身份执行，先备份官网、证书和 Nginx 配置。确认官网路径、读权限和磁盘空间。不要复制开发数据库或运行演示初始化。

```bash
set -eu
cd /home/project/lbw-ops
sha256sum -c lbw-docker.tar.gz.sha256
test ! -e app
tar -m --no-same-owner --keep-old-files -xzf lbw-docker.tar.gz
python3 prepare.py
test -f /html/lbw/news/index.html
test -z "$(find /html/lbw -type l -print -quit)"
cp -R /html/lbw data/ops/sites/lbw
chmod -R u+rwX data/ops/sites/lbw
docker compose config -q
docker compose build api
docker compose up -d --wait mysql
docker compose run --rm api python -m tools.production init-lbw
docker compose up -d --wait
curl -fsS http://127.0.0.1:18080/health
docker compose exec api python -m tools.check_distribution --browser
docker compose exec api /opt/content-ops/social-auto-upload/.venv/bin/python tools/test_toutiao_offline.py
```

只创建陇八味和终端输入的超管。初次登录后再导入官网资讯。此时仅用于验收，未挂载正式官网，禁止进行正式上下架。MySQL 仅容器内网可访问。单独加密备份 .env、api.env，禁止提交到 Git 或分享 docker compose config 输出。升级保留 data 和密钥，不重新运行 prepare.py 和 init-lbw。容器中的 /opt/content-ops 是镜像内部路径。

## 正式接入

先确认后台域名解析和独立证书，按实际证书位置调整 ops.dstx-lbw.com.conf。由管理员审核并作为独立站点放到 /etc/nginx/conf.d，先 nginx -t 再 reload，勿覆盖 lbw.conf。确认公网仅需 HTTPS 入口且无容器端口对外暴露。确认 /html/lbw 已备份且容器用户可写必要文件，Nginx 可读新文件，SELinux 策略允许访问。不要对官网执行全目录改属主或关闭 SELinux。检查官网工作副本和线上内容一致。

```bash
docker compose -f compose.yaml -f live.yaml up -d --wait
curl -fsS https://ops.dstx-lbw.com/health
```

此后更新、启动都带上相同的两个 -f 参数。仅运行 docker compose up 会回到隔离预览。停止分发和官网写入后再切换。切回预览不会撤销已经发布的文件。升级前备份 data/ops、官网、配置、镜像版本，另行执行数据库逻辑备份并验证可恢复性。

```bash
umask 077
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" exec mysqldump --no-tablespaces --single-transaction -u lbw_app lbw_ops' > "backups/lbw-$(date +%Y%m%d-%H%M%S).sql"
```

## 当前 CentOS 7 服务器的运维说明

现有 /home/project/lbw-ops 使用离线配置，无需重新解压或初始化。正式环境的 .env 已设置 `COMPOSE_FILE=compose.yaml:ecr.yaml:offline.yaml:live.yaml`。最后一项将 `/html/lbw` 挂载到容器的 `/var/lib/content-ops/preview/site`。升级时必须保留此项，否则上下架仅影响预览区。在该目录执行 docker compose ps 和 docker compose up -d --no-build --wait。不要贴出 .env、api.env 或 docker compose config 的完整输出。离线构建文件在 app/Dockerfile.runtime、app/Dockerfile.offline、app/offline、app/converter，迁移时需单独保存。

### 接入后台域名

下列命令由管理员在 root 终端执行。先申请覆盖 ops.dstx-lbw.com 的证书，放置完整证书链和私钥，私钥只允许 root 读取。检查项目内的 ops.dstx-lbw.com.conf，确认内容符合预期。已存在的站点不可覆盖。

~~~bash
(
set -e
cd /home/project/lbw-ops
test -s /etc/nginx/cert/ops.dstx-lbw.com.pem
test -s /etc/nginx/cert/ops.dstx-lbw.com.key
openssl x509 -in /etc/nginx/cert/ops.dstx-lbw.com.pem -noout -subject -dates
dst=/etc/nginx/conf.d/ops.dstx-lbw.com.conf
test ! -e "$dst"
tmp=$(mktemp /etc/nginx/conf.d/ops.XXXXXX)
install -m 0644 -o root -g root ops.dstx-lbw.com.conf "$tmp"
echo "c0e470fd1191eb8df1b97aa305cd18fb5b192093c9507d8246fd8f22cd1c1325  $tmp" | sha256sum -c -
mv -n "$tmp" "$dst"
if nginx -t; then
  systemctl reload nginx
else
  mv "$dst" "$tmp"
  exit 1
fi
curl -fsS --resolve ops.dstx-lbw.com:443:127.0.0.1 https://ops.dstx-lbw.com/health
curl -fsS --resolve www.dstx-lbw.com:443:127.0.0.1 https://www.dstx-lbw.com/news/index.html -o /dev/null
)
~~~

上线后台域名不会自动启用官网写入。启用前先备份 /html/lbw，在预览副本上导入现有官网资讯并核对列表。正式同步前确认 /html/lbw、news、assets、news/images 等所需目录写权限、SELinux 策略和回滚方案。不要将整个 /html 授权给容器。当前服务器已启用正式挂载。容器运行用户通过目录 ACL 获得上述四个目录的写权限。恢复备份后需核对权限，并执行 `docker compose up -d --no-build --no-deps --wait api` 后复核实际挂载。此前通用示例的两个 -f 参数不适用于这台服务器。

## 新租户接入官网

1. 在客户管理新建租户。生产环境会为新租户预留独立路径，已有工作目录和发布目标保持不变。如果候选目录已有文件或和其他租户重叠，需由平台管理员在官网配置中核对和分配。
2. 从客户详情读取官网工作目录。例如容器内 `/var/lib/content-ops/sites/tenant-12` 对应当前部署目录下的 `data/ops/sites/tenant-12`。只复制该租户自己的站点文件。系统不自动从域名下载文件，也不自动创建线上站点。
3. 在官网配置中保存品牌名称和官网地址，刷新检查文件。需要 `index.html`、`news/index.html` 和 `css/style.css`。文件已就绪仅表示基础文件存在。首页和资讯列表需含兼容的 `news-grid` 卡片区，详情页沿用列表页的页眉页脚。先验收预览、图片、列表、站点地图和下架效果。
4. 本机模式下，新租户通常输出到 `/var/lib/content-ops/preview/tenants/12/site`，以客户详情显示的路径为准。正式接入需单独备份该客户官网并将其 Nginx 站点根目录单独绑定到这个输出目录。复用 live.yaml 时保留原挂载，新增一项，每个目录只对应一个租户。请勿将工作目录与正式目录指向同一位置。
5. 重建 API 容器并刷新页面。已挂载目录只说明容器在目标路径检测到挂载点，仍需核对挂载来源、权限和公网效果。发布驱动由服务环境统一选择，只有远程模式配置 FTPS 凭据。
