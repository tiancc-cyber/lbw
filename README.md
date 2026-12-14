# 内容运营平台

**首次上线或升级请阅读 [服务器部署与验收](deploy/README.md)。** 生产环境不运行演示数据脚本。下文包含历史开发记录，以部署文档为准。

多平台分发的现行功能、部署与验证流程见[多平台分发与验收](docs/多平台分发.md)。下方历史开发记录保留作参考。

多租户 SaaS 后台。第一版聚焦一件事：**客户在后台发布资讯，一键同步到自己的官网**。把这条链路做扎实，其余能力按节奏后置。

## 一句话定位

客户登录后台，用 Markdown 编辑器写资讯（可直接粘贴 AI 排版好的内容），点发布，官网的品牌资讯模块自动更新。不用手动改 HTML、不用自己传服务器。

## 第一版闭环

```
后台编辑资讯（标题/正文必填，封面图选填，可套用内置排版）
    → 点发布
    → 系统用一套通用官网模板 + 租户品牌配置全量重渲染品牌资讯模块
    → 增量同步到官网工作副本和部署目标，FTP 模式回读校验
    → 官网列表、详情、首页、结构化数据和站点地图同时更新
```

## 一期范围（做）

| 模块 | 内容 |
|---|---|
| 多租户底座 | 租户隔离、登录、角色权限（owner/admin/editor/viewer） |
| 平台管理 | 平台管理员视角：查看全部公司与用户、新建/启停租户、新建/编辑用户与角色分配 |
| 后台界面 | 标准管理后台布局：侧边栏导航、顶栏面包屑、多标签页、工作台仪表盘 |
| 资讯管理 | 标题/正文必填、封面图选填、Markdown 编辑器（兼容 HTML 粘贴）、内置排版模板、草稿/发布状态 |
| 官网模板 | 一套通用模板，列表页 / 详情页 / 首页资讯预览区三套视图，按租户品牌配置渲染 |
| 官网同步 | 重建资讯索引，增量同步文件，下架原文归档至后台 |
| FTP 凭据 | 用户自行填写用户名/密码，加密入表；租户隔离，任何接口不回显明文 |

## 不做（后置）

| 能力 | 阶段 |
|---|---|
| md 知识库 + GEO 内容生成 | 二期 |
| 品牌事实中心 + 多端同步（官网/公众号/头条/抖音） | 二期 |
| 公众号/抖音等内容发布 | 二期 |
| 舆情监控、官网自动扫描整改 | 三期 |

## 文档导航

- [一期设计（完整）](docs/一期设计.md) — 架构、数据库表、资讯管理、模板渲染、FTP 部署、分期

## 关键决策（已定）

1. **第一版最小闭环**：后台发布资讯 → 同步官网。其余一律后置。
2. **数据库**：MySQL，共享库 + `tenant_id` 行级隔离。
3. **官网模板**：一套通用模板 + 租户品牌配置，不做每户定制。
4. **静态文件**：只接管品牌资讯模块，不接管整站；官网可修改（当前预览态）。
5. **全量重渲染**：按已上线清单重建列表与首页，增量更新详情、图片和站点地图。一期只做 FTP，Git/接口后置。
6. **FTP 凭据**：由租户在后台自行填写用户名与密码，AES-256-GCM 加密存表；严格租户隔离，明文不回显、不落日志，仅 owner/admin 可管理。
7. **编辑器**：Markdown 编辑器，兼容 HTML 粘贴（AI 排版内容可直接贴入），危险标签白名单过滤；保留原始 HTML 内联样式。
8. **内置排版**：提供几套默认排版模板（Markdown 骨架 + 详情页样式标识），一期系统内置，租户选用不自建。
9. **资讯必填项**：标题、正文必填；封面图选填，无封面时详情页隐藏封面区、列表卡片用品牌默认占位图。
10. **技术栈**：前端 Vue 3 + TypeScript + Vite + Element Plus + md-editor-v3；后端 Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic；数据库 MySQL 8.0；对象存储 MinIO；一期任务调度用 APScheduler + 表轮询，不引入 Redis/MQ。
11. **部署方式**：生产用 Docker Compose 四容器编排（nginx / FastAPI / MySQL / MinIO），只暴露 nginx 对外端口；本机开发不依赖 Docker，用 uv + 本机 MySQL，存储与部署目标走本地适配器跑通全链路。密钥经 `.env` 注入，不进镜像与代码库。
12. **模板基线**：通用模板提取自 `陇八味官网-新版`，增量更新资讯、图片、首页和站点地图；一期不设审核流，状态为 `草稿 → 待同步 → 已上线`。
13. **后台形态**：参考 zq-platform 的专业后台结构重做界面——侧边栏分组菜单、顶栏面包屑与租户切换、多标签页、工作台仪表盘；不搬其低代码全家桶（依赖 PostgreSQL/Redis/Vben monorepo，本机跑不动），只取界面形态与 RBAC 思路。
14. **平台管理员**：`users.platform_role = super_admin` 为平台级角色，可跨租户访问与管理；普通用户严格限定在所属租户。JWT 携带平台角色，接口层二次校验。
15. **双视角**：平台方有客户总览（按客户看数据+配置），可「进入客户系统」操作后「返回平台总览」；进入时顶部横幅标识当前客户视角，客户本人无切换能力。
16. **租户自助**：租户 owner/admin 可自行创建/管理本租户成员；各租户可独立配置后台名称、Logo、主题色，超管在客户配置中也可修改。
17. **文件管理**：新增官网文件浏览与在线编辑（本机读写预览目录，生产走 FTP），只支持文本类文件；直接改文件会被下次资讯发布覆盖，页面已提示。
18. **品牌分离**：平台品牌（`platform_settings` 单例）与客户品牌（`site.brand_json`）严格分离——超管平台视角显示平台名称（默认「内容运营平台」），进入客户系统后才显示客户后台品牌；后台品牌名取 `brand.platform_name/brand_name/租户名`，绝不用官网 `site_name`（避免左上角出现「XX 官网」）。平台名称/Logo/主题色可在「平台设置」页修改。
19. **主题色即时生效**：主题色通过 `--el-color-primary` 系列 CSS 变量动态注入，保存后无需刷新即可改变按钮/菜单/标签页颜色；客户改自己的主题色只影响自己系统，超管改平台主题色只影响平台视角。
20. **客户管理合并**：原「客户总览」与「租户管理」合并为一个「客户管理」表格页，一个客户一行，支持新建/编辑/启停/搜索；点客户名或「查看详情」进入独立客户详情页（不再是悬浮窗），页内查看官网配置、FTP 脱敏信息、改客户品牌、管理该客户成员。
21. **资讯页合并**：「新建资讯」不再是独立菜单，而是「资讯管理」页内的一键抽屉操作；新建/编辑共用同一编辑器组件，列表页内闭环完成。
22. **用户管理归属**：平台「用户管理」默认只显示平台自有账号，并提供范围（平台自有/全部）、租户、关键字筛选；客户自己的成员统一在「客户管理 → 详情」里新建/改角色/移除。
23. **文件管理路径**：文件浏览路径从「站点根目录」开始展示面包屑（本机标注为本地预览目录，FTP 标注服务器目录），可逐级点击跳转，不再让人误以为是磁盘根路径。
24. **响应式会话**：视角状态统一由 `frontend/src/store/session.ts` 管理（reactive + localStorage 双写）。所有「进入客户系统 / 返回平台」入口都走 `enterTenantView` / `exitTenantView`，不再直接散写 localStorage——直接读 localStorage 的 computed 缓存不会失效，是品牌、主题色、菜单切换无效的根因。`router-view` 额外绑定视角 key，切换时重建页面，避免数据沿用上一视角的缓存。
25. **工作台数据**：修复 `DashboardView.load()` 内局部变量 `customers` 遮蔽外层同名 ref 导致「客户数据」表格永远为空的问题；平台视角统计卡片改用 `isPlatformView` 判断，超管进入客户系统后显示客户维度统计（本租户资讯/已上线/同步记录），不再显示平台汇总。
26. **官网配置归属**：官网配置是租户级功能。超管平台视角的侧边栏与工作台快捷入口均不展示该项，查看某个客户的官网配置走「客户管理 → 详情」；客户视角下正常显示官网配置与成员管理。
27. **keep-alive 缓存键**：页面 key 必须同时包含视角和路由路径。Vue 3 的 `keep-alive` 只用 `vnode.key` 作缓存键（不会叠加组件类型），只按视角设 key 会让所有页面共用同一份缓存——点击菜单后地址栏变了但内容一直停在工作台。
28. **官网资讯导入**：资讯管理提供「导入官网资讯」按钮，从官网源目录的 `news/index.html` 卡片与详情页正文扫描登记（列表外的独立详情页也纳入，无正文的跳转占位页跳过）。按文件名 slug 去重，默认不覆盖已有索引；保留原 URL、分类、日期与摘要，导入即为「已上线」。正文不再复制进数据库，详情/编辑时按需从官网文件读取。
29. **文件管理接真实官网**：本机文件管理根目录由发布预览包改为配置的官网源目录（`SITE_SOURCE_DIR`），展示全部目录与文件（含 `assets/` 下图片）；图片支持在线预览，文本文件仍可在线编辑并提示会直接影响线上源文件。后台草稿**首次发布**时才把详情页写入官网 `news/{slug}.html`；已上线资讯以文件为真源，后续发布/下架只改状态和静态包，不覆盖已有源文件。
30. **文件管理权限（第一期）**：文件管理默认且仅平台超管可用。客户侧不显示该菜单，也不提供申请/审批界面——直接输入 `/site-files` 会被路由守卫弹回工作台，后端文件接口同样拒绝（403）。后端已预留 `file_access` 授权字段与申请/审批接口，第二期需要开放客户使用时再接前端界面，无需重做数据层。
31. **多租户资讯与文件**：超管平台视角的「资讯管理 / 文件管理 / 企业知识库 / 公众号配置 / 一键发布」都能看到并操作**所有平台**的数据（列表带「所属平台」列与租户筛选），不再默认落在某个客户。导入/编辑/发布/删除等接口支持 `tenant_id` 查询参数（仅超管），普通用户传别人的 `tenant_id` 一律 403。
32. **官网文件地址入库**：每个平台的官网文件根目录与访问地址存 `site_configs.source_path / site_url`（官网配置页可填）。资讯导入与文件管理都读这个配置——各平台导入的是**自己官网**的资讯，未配置的平台明确报错并提示，绝不回退到写死的陇八味目录，避免串台。
33. **资讯源文件地址**：`news_articles.source_file` 记录资讯在官网源文件里的相对路径（如 `news/xxx.html`）。导入自动写入，新建资讯可手填；列表页可一键跳转文件管理并打开该文件，方便之后在服务器上定位修改。
34. **任务分发已移除（2026-12-07）**：按需求删除「任务分发」模块的全部代码——后端接口/模型/DTO/测试、前端页面/路由/菜单/顶栏提醒铃铛、数据库 `publish_tasks` 与 `task_notifications` 表均已清理，旧 `/api/tasks` 返回 404。发布能力由下方「一键发布」承接。
35. **FTP 凭据可改、端口默认 22**：官网配置页的 FTP 凭据（服务器地址/端口/用户名/密码/目标目录）随时可改——密码只写不回显，留空保留原密码，改密码/用户名直接保存即生效（API 已实测）。默认端口统一为 **22**（前端表单初始值、后端 DTO 与模型列默认值三处一致）；FTP 协议标准端口是 21，SFTP 是 22，以服务器实际配置为准（表单旁有提示）。保存前做必填校验（服务器地址/用户名必填，首次配置必须填密码），保存成功提示当前用户名，避免"改了没反应"的误解。
36. **企业知识库（GEO 品牌事实库）**：新增「企业知识库」模块（`knowledge_docs` 表 + `/api/knowledge` 接口）。每家企业维护自己的知识条目（分类：公司简介/菜品信息/荣誉资质/产品工艺/新闻动态/品牌人物/其他，Markdown 内容 + 关键词），供内容生成与 AI 检索引用。权限与资讯一致：**企业只能看自己的，超管平台视角可跨租户查看全部、可切换平台维护**（`all=true` + `tenant_id` 参数，普通用户越权 403）；owner/admin/editor 可编辑，viewer 只读；删除为软删除。陇八味的初始知识库（9 条：公司简介、菜品清单、荣誉资质、面型性格、汤底工艺、品牌历程、助农实践、品牌人物、公众号公告）由 `python -m tools.import_knowledge` 从《GEO标准化信息.docx》整理导入，按标题去重不覆盖用户编辑。

37. **公众号配置（白名单）**：新增「公众号配置」页面（`wechat_accounts` 表 + `/api/wechat/accounts`）。企业自行添加/编辑/删除多个公众号，每个配置**自定义名称（发布时供识别）+ AppID + AppSecret**（+ 备注/启停）；AppSecret 以 AES-256-GCM 按租户加密入库、**绝不回显**，编辑时留空表示保留原密钥；同租户内名称或 AppID 重复会拒绝。权限沿用多租户作用域：企业只见自己的，超管可跨租户维护（`all=true` / `?tenant_id=`）。改密钥或 AppID 会立即清掉 token 缓存。

38. **一键发布到公众号草稿箱**：新增「一键发布」页面（`draft_articles` 表 + `/api/wechat/publish`）。可粘贴带样式的 HTML 文章（标题/作者/摘要/正文），iframe 沙箱预览；封面支持上传，未上传时自动提取正文第一张 `<img>`，上传微信永久图片素材取得 `thumb_media_id`；微信 `access_token` 内存缓存（7000 秒，提前过期），发布前清洗 script/事件属性等危险 HTML。发布时列出全部已配置公众号，**支持多选，也可只选一个**；支持一次选择多篇文章，逐公众号建一条多图文草稿（单批最多 8 篇）；返回逐篇逐号的成功/失败结果与错误原因，失败不影响其他文章。权限：owner/admin/editor 可发布，viewer 只读；跨租户混用文章/公众号返回 400。

39. **公众号填写引导与白名单说明（2026-12-07）**：新增公众号弹窗里的 AppID / AppSecret **没有默认值**——输入框加 `autocomplete="off"`（密钥用 `new-password`）、独立 `name`，并在 `@opened` 后再清一次，修复浏览器密码管理器把登录用户名（如 `superadmin`）自动填进 AppID 的问题。页面新增「配置说明」按钮和表单内快捷入口，弹窗讲清：① 微信开发者平台（<https://developers.weixin.qq.com/platform/>）→ 我的业务 → 公众号/服务号 → 基础信息 → 开发信息里复制 AppID、重置 AppSecret（只显示一次、旧密钥约 10 分钟失效、冻结报 40243）；② API IP 白名单填**后端服务器出口公网 IP**（`curl ifconfig.me` / EIP），支持具体 IP 和 CIDR、不支持 `IP:端口`，保存后数分钟生效，每个公众号单独配置，`40164` 报文中带真实 IP、`61004` 表示 token 接口未加白；③ 密钥泄露要重置并回本页更新（自动清 token 缓存）。附微信官方文档链接。

40. **发布弹窗公众号选择改下拉（2026-12-07）**：「发送到公众号草稿箱」弹窗里原双列 checkbox 列表（带滚动条、选中框偏大）改为 `el-select multiple`：一个下拉完成多选/单选，支持按公众号名搜索、标签折叠（悬停看完整名称），停用的公众号不可选；去掉「全选/清空」按钮，保持弹窗简洁。发布校验仍是至少选一个公众号、只能选启用且同租户的账号。

41. **发布状态、发布历史与物理删除（2026-12-07）**：`draft_articles` 增加 `publish_status`（待发布 pending / 已发布 published / 部分发布 partial / 发布失败 failed，按最近一次发布刷新）、`published_at`、`publish_count`；列表新增「发布状态」列（带最近发布时间与累计成功次数），一眼看出是否发过。新增 `wechat_publish_logs` 发布历史表：每次发布按「文章 × 公众号」追加一条，记标题/公众号/成功失败/错误/草稿 ID/时间，**文章物理删除后历史仍保留标题快照**；「一键发布」页新增「发布历史」弹窗，沿用 `all=true` / `tenant_id` 作用域。发布成功后弹确认框询问是否物理删除已成功文章（按钮：物理删除 / 保留文章），删除调 `DELETE /api/wechat/articles/{id}?hard=true`（仅非待发布文章允许，历史解除关联不清空）；取消则保留原文。老库由 `init_db()` 轻量补列，生产新增 Alembic 迁移 `20261207_wechat_publish_history`。

42. **资讯正文以官网文件为真源 + 下架状态（2026-12-07）**：`news_articles` 只保留 slug/标题/分类/日期/摘要等索引，`body_md/body_html` 对已上线资讯留空；新增 `source` 字段区分 `site`（官网文件为真源）与 `manual`（后台草稿）。导入改为现场扫描官网 `news/`，只登记元数据；详情接口按需从源文件读回正文，编辑已上线资讯时写回官网 `news/{slug}.html`，发布静态包时从文件补水但不回写数据库。状态扩展为 `1草稿 / 2待同步 / 3已上线 / 4已下架`：**下架将原稿归档至后台并从官网与部署目录移除公开详情及入口**，重新上架恢复原地址；强制导入也不会把下架状态冲掉。后台新建文章仍是草稿（正文在库），首次发布时渲染成官网详情页文件后清空库内正文；已上线资讯禁止直接删除索引，只能下架。前端状态筛选/列增加「已下架」，操作区分发布/上架/下架/删草稿。老库由 `init_db()` 补 `source` 列，生产新增迁移 `20261207_news_file_source`（同时把已上线资讯的库内正文清空）。

43. **抖音图文发布（超管试点，2026-12-09）**：新增「抖音」模块（`social_accounts` + `social_publish_logs` 表、`/api/social/*` 接口），第一期仅平台超管可用。复用 `social-auto-upload` 的 `sau` CLI，通过子进程调用，外部工具代码不混入后端；工具目录、命令路径、超时全部走 `.env` 配置。cookie（Playwright `storage_state` JSON）用现有 AES-256-GCM 按租户加密入库、绝不回显，发布时临时落盘、命令结束后回读并删除明文；`--account` 自动加 `t{tenant_id}_` 前缀，避免跨租户串号。前端：超管专属「抖音配置」页可**扫码添加多账号**（后端后台线程跑 `sau douyin login`、轮询二维码 PNG 并以 data URL 下发、扫码成功后 cookie 加密入库）、检查登录态、重新扫码、软删除；「一键发布」页顶部切「微信公众号 / 抖音图文」，公众号沿用文章→多号发草稿箱，抖音走账号→多图→图文发布并带发布历史。图片最多 35 张、单张 ≤10MB、标题 ≤20 字、话题 ≤5 个。权限后续开放给租户时，只需替换 `require_social_scope` 依赖，数据层不用改。

44. **配置合并 + 一键分发到多平台（2026-12-09）**：把「公众号配置」「抖音配置」合并为单一「平台配置」页（`PlatformConfigView.vue`），顶部 tab 切平台，以后加平台只加 tab 不再膨胀菜单；页面对租户开放，抖音 tab 仅 `isSuperAdmin` 可见，两个原配置页改为可嵌入组件（支持 `embedded` / `scopedTenantId`）。「一键发布」升级为「一键分发到多平台」。原 `wechat-publish` 路由移除（草稿文章数据与接口保留）。

45. **一键分发改为内容表格 + 后选平台（2026-12-09）**：按真实使用场景重做——同一内容可发多平台，不同内容各自对应不同平台，且平台可后选。新增 `distribute_items` 表（迁移 `20261209_distribute_items`、`20261209_distribute_body_format`）持久化内容条目（标题 / 正文原文 / 正文格式 / 摘要 / 图片 keys / 话题 / targets / status / last_result）。后端 `/api/distribute/items` 增删改查（PATCH 支持后改 targets），`POST /api/distribute/run` 接收内容 id 列表，逐条按各自 targets 发布并汇总，未选平台的内容跳过；`services/distribute.py` 抽出 `_dispatch()` 供单条/批量复用，`split_targets()` 把 `[{platform, account_id}]` 拆成各平台账号。原 `POST /api/distribute` 单内容接口保留兼容。前端 `DistributeView.vue` 改为表格：先「添加内容」上传（可暂不选平台），逐行「选择平台」多选公众号/抖音账号（可后改、可清空），勾选已选平台的内容后「一键分发」；未选平台的行不可勾选、不计入，结果矩阵按「内容 × 平台 × 账号」展示。`image_urls` 由后端存储层生成随列表返回，前端不猜路径。抖音目标仍仅超管可用，租户 403。

46. **正文支持 Markdown/HTML + 平台规则校验（2026-12-09）**：内容正文原文存 `body_format`（md/html），编辑弹窗用 `md-editor-v3` 编辑 MD 或 textarea 贴 HTML，支持上传 `.md/.html/.txt` 按扩展名自动识别格式。后端 `_dispatch()` 发布前统一走 `render_content()`：md 用 `content.render_body`（markdown-it + bleach 白名单净化）转 HTML，html 原样，公众号取 HTML 正文、抖音转纯文本。标题字数限制从 placeholder 改为输入框 suffix 的 tooltip 问号图标（公众号 ≤200、抖音 ≤20 + 至少 1 图 + 话题 ≤5）；「添加内容」弹窗内即可选平台（可选，不填也能存），**按所选平台校验**，不满足阻止保存并在前端提示。后端 `validate_for_targets()` 在 create/patch/run 三处二次校验，避免绕过前端。

47. **预览/平台选择/封面修正（2026-12-09）**：① 在线预览改为 `POST /api/distribute/preview`，后端按 `body_format` 渲染成带样式的完整 HTML，前端 iframe 展示渲染结果（不再展示 Markdown 源码）。② 发布平台从平铺复选框改为 `el-select multiple` 下拉多选（添加内容弹窗与后选平台弹窗均是），空列表显示引导文案；平台名与选择器同行对齐，标题 tooltip 图标移到输入框 suffix。③ `distribute_items` 加 `cover_key`（迁移 `20261209_distribute_cover`），编辑弹窗「公众号封面」用 `wechatApi.uploadCover` 上传，发布时公众号封面取该 key、留空回退正文首图（复用 `prepare_cover`）。④ 查证 sau 抖音**不支持草稿箱**：CLI 只有 `upload-note/video` 的立即发布与 `--schedule` 定时，源码无 draft 逻辑，抖音只能直发或定时。测试 36 项全过，`npm run build` 通过。

48. **平台配置表格精简（2026-12-10）**：`PlatformConfigView.vue` 用 tab + 顶部租户选择器承载平台，`WechatAccountView.vue` / `DouyinAccountView.vue` 内嵌时不再重复显示「所属平台」列（独立页面仍保留）。`npm run build` 通过。

49. **抖音账号标识改为自动生成（2026-12-10）**：`SocialAccountCreate` 移除 `account_key` 必填项，服务端 `generate_local_key()` 生成 `dy_{UTC时间}_{8位随机串}` 再经 `build_account_key()` 加 `t{tenant_id}_` 前缀，撞号时最多重试 5 次；用户传入的 `account_key` 一律忽略。前端「添加抖音账号」弹窗删除该输入框，只填账号名称/cookie/备注/状态，列表仍展示系统生成的标识。`pytest` 36 项全过，`npm run build` 通过，后端已重启。

50. **抖音定时发布接入（2026-12-10）**：不改 sau，复用其 `upload-note --schedule`（格式 `%Y-%m-%d %H:%M`，sau 要求 >2 小时）。后端 `social_upload.normalize_publish_at()` 统一校验（2 小时～14 天），`publish_note()` 命中时追加 `--schedule`；`DistributeTargetIn` 与 `SocialPublishRequest` 增加 `publish_at`，`_validate_targets()` 保留该字段，`douyin_schedules()` 按账号透传，公众号不受影响；`/api/social/publish` 与兼容版 `/api/distribute` 也支持。前端「添加内容」和「选择平台」弹窗给抖音目标加 `el-date-picker`（限 2 小时～14 天，同一内容抖音账号共用同一时间），表格与结果矩阵展示定时时间。`pytest` 37 项全过，`npm run build` 通过（顺带修复结果矩阵 `item_title` / `item_id` / `publish_at` 被响应模型过滤的问题）。注意：定时是提交时交给抖音、到点由抖音发，不是本地定时器；最终提交仍由 sau 自动完成。

51. **发布平台配置 UI 重构（2026-12-10）**：「添加内容」和「选择平台」弹窗不再按平台平铺表单，改为**单个分组多选下拉**（`el-option-group`，平台名右侧带简短说明）选平台，选中后才在下方展开对应平台的配置卡片——公众号卡片含目标账号与封面上传，抖音卡片含目标账号、定时时间、图片上传与话题；取消勾选时自动清空该平台的残留配置。新增平台只需在 `PLATFORM_GROUPS` 加一项并在模板补一张卡片，不再把表单撑长。`pytest` 37 项全过，`npm run build` 通过。

52. **扫码登录二维码体验修复（2026-12-10）**：二维码由 sau 启动浏览器后才落盘，前端轮询期间显示明确进度文案（"正在启动浏览器并获取二维码，通常需要 5–15 秒"），并展示已生成秒数、≥90 秒提示可能过期。新增「刷新二维码」按钮：`POST /api/social/accounts/{id}/login?force=true` 终止旧扫码进程（`run_login_command` 保存 Popen 句柄 + `stop_login_process`，避免多个浏览器抢同一个二维码文件）并重启登录；`login_status` 返回 `qrcode_at` 与 `message`。sau 未改动（其"二维码失效"自动刷新依赖旧版页面文案，新版识别不到）。`pytest` 38 项全过，`npm run build` 通过，后端已重启。

53. **测试与开发库隔离（2026-12-10，事故修复）**：用户刚保存的公众号账号"消失"，排查结论是**已落库、被测试硬删**——`tests/test_wechat.py` 等文件的 `_cleanup()` 直接对开发库 `data/content_ops.db` 执行 `WechatAccount.delete()` 整表清理（`social_accounts` / `distribute_items` / `draft_articles` 等同理），pytest 每次运行都会清空这些业务表。修复：`tests/conftest.py` 顶层在导入任何 app 模块前把 `DATABASE_URL` 指到临时目录的独立测试库（pydantic-settings 环境变量优先于 .env），`_reset()` 先 `init_db()` 保证建表。验证：往开发库插入哨兵 wechat_accounts 行 → 跑全量 pytest → 哨兵存活、users/audit_logs 计数不变。**副作用说明：此前每次跑 pytest 都会清掉公众号/抖音账号与草稿，历史数据已不可恢复，需重新添加。**

54. **后端切换到服务器 MySQL（2026-12-10）**：`DATABASE_URL` 由 SQLite 改为 `mysql+pymysql://root:***@10.254.15.13:3306/ops?charset=utf8mb4`（密码特殊字符 URL 编码：`!`→`%21`、`@`→`%40`、`#`→`%23`）。ops 库原为空库，`init_db()`（create_all）建 17 张表；随后用 pymysql 脚本按 **MySQL 列序**（SQLite 因 ALTER 加列顺序不同，需按 information_schema 列序取数）把 SQLite 全量数据迁入：users 51、tenants 2、tenant_members 50、audit_logs 197、deploy_tasks 95、platform_settings 1、site_configs 2，迁移前后逐表计数一致。验证：重启后端后 superadmin 登录正常、`/api/auth/me` 返回双租户、`/api/tenant-users` 可见 49 条、wechat/distribute 为空（与源库一致）。引擎本就兼容非 SQLite URL（`pool_pre_ping=True`，`connect_args` 仅 SQLite 注入），模型全为标准类型，无需改代码。**注意：本地开发此后依赖服务器可达；测试仍走独立临时 SQLite，不受影响。**

55. **抖音扫码登录判定重写（2026-12-10，修复"手机确认后网页一直卡住"）**：根因是 sau 的 `_is_douyin_login_completed` 依据「URL 跳到 `/creator-micro` + 页面无二维码元素」判定成功，新版抖音登录后页面只要出现任何二维码图片（推广弹窗等）就永远判定失败，用户在手机确认后前端一直转圈直到超时。修复：新增自研登录脚本 `backend/tools/douyin_login.py`（以 sau venv 的 python 运行，复用 sau 的二维码提取/落盘约定），**成功判定改为浏览器上下文出现 `sessionid` cookie**，与页面文案/URL 无关；二维码失效时脚本自动点击刷新并落新 PNG（前端弹窗实时跟着换码）；`venv_python()` 从 sau 路径推导 venv 解释器；`stop_login_process` 在 Windows 用 `taskkill /T /F` 连带杀 Chromium 子进程。sau 本身零改动。验证：脚本 6 秒冒烟（二维码落盘 + JSON 事件 + 超时退出码 2）、`pytest` 38 项全过（登录命令断言同步更新）、后端已重启。

56. **扫码确认卡住二次定位 + 改有头模式（2026-12-11）**：用户反馈"手机扫码确认后页面仍不变"。加实时诊断日志（`backend/data/douyin_login_debug.log`，每 5 秒记录 URL/cookie 名/页面文案）后确认：网页在扫码后确实变成"需在手机上进行确认"（**扫码已成功**），但之后 cookie 始终无 `sessionid`（**手机确认后网页没登进去**）；sau 原版与自研脚本均卡此处，判定为 **headless 无头模式被抖音风控拦截确认环节**，非判定逻辑问题。修复：`douyin_login.py` 默认改为**有头模式**（`headless=False`，补 `--no-sandbox --disable-blink-features=AutomationControlled`，有头下用户可直接操作浏览器完成确认），无桌面环境可设 `DOUYIN_LOGIN_HEADLESS=1` 退回无头；`launch` 事件记录当前模式。验证：force 重启后日志出现 `launch headless:false` → `ready` → 新二维码落盘。**验收结果：有头模式扫码登录成功**（12:18:23 cookie 落库，`has_cookie=1`），证实 headless 确为根因。

57. **扫码结果弹窗 UI 修复 + 浏览器窗口显眼化（2026-12-11）**：① 用户反馈"登录成功了还显示二维码生成中/重新发起扫码"——根因是 success 时 `qrcode` 被置空但模板仍按 `v-if=qrcode` 走占位分支，按钮条件也只看 `running`；后端取走 cookie 后状态变 `done`，前端未当成功。修复：`DouyinAccountView.vue` 的 `pollLogin` 把 `success`/`done` 都判成功并锁定 `loginStatus='success'`，二维码区按 success/failed/running 分别渲染成功图标/失败图标/二维码，按钮按状态显示（成功只留「关闭」）。② 有头浏览器窗口加 `--window-size=1120,860 --window-position=80,60` + `viewport`，启动与扫码确认时两次 `page.bring_to_front()` 自动置前；DOM 检测补 `confirm`（"需在手机上进行确认"/"确认登录"）文案，命中时 `scanned_focus` 置前。③ 提示文案说明会弹浏览器窗口、须手机点确认、无桌面可设 `DOUYIN_LOGIN_HEADLESS=1`。`pytest` 38 项全过，`npm run build` 通过（仅原有 chunk 体积提示）。

58. **分发表格状态显示 + 勾选逻辑修正（2026-12-11）**：① 用户反馈"选了平台却显示未选平台"——根因是状态列 `statusLabel` 只认 published/partial/failed，后端 `draft` 状态（已选平台但还没分发过）落到兜底分支显示成"未选平台"。改为先看 `targets.length`：无目标才显示"未选平台"，有目标时按状态显示 draft→"待分发"/published→"已发布"/partial→"部分成功"/failed→"失败"，`statusType`/`statusLabel` 均改收 `Row`。② 用户明确"一键分发应由用户勾选决定，不是所有选了平台的都发"——移除 `loadRows` 里自动把所有有平台内容塞进 `checkedIds` 的逻辑，改为每次加载/切换平台都清空，勾选完全由用户手动控制（表格 `:selectable` 仅限制无平台内容不可选）。`npm run build` 通过。

59. **分发失败原因直接展示（2026-12-11）**：用户反馈发布失败只看得到"失败"状态、看不到原因。后端 `_error_from()` 改为合并 sau 的 stdout/stderr（此前只取 stderr，stdout 里的真实原因会丢）；`_dispatch()` 对公众号/抖音失败结果补兜底文案，空错误也会写进 `last_result` 与各平台发布历史（不再只留空值）。前端分发表格状态列扩为「状态 / 失败原因」，直接按 `账号：原因` 展示失败摘要（最多两行、hover 看全文），并为有结果的行加「查看结果」入口；分发结果弹窗的「失败原因」列改为完整换行显示，不再被 tooltip 截断。新增测试覆盖失败原因随 `/api/distribute/run` 返回、写入 `last_result`、落入公众号/抖音发布日志，以及 stdout/stderr 合并。`pytest` **40 项全过**，`npm run build` 通过，后端已重启。

60. **抖音"检查有效但发布失败"根因修复（2026-12-11）**：用户反馈检查按钮显示登录态有效，但分发仍失败。查 sau 日志确认：检查走 `cookie_auth` 打开上传页且未见登录文案， cookie 确实有效；发布失败发生在 `upload_note_content()` —— sau 只等 URL 命中 `**/creator-micro/content/post/image?**` 就固定 `sleep(1)` 并开始填标题，实测 URL 命中后编辑器 DOM 尚未渲染，随后 `input[placeholder*="填写作品标题"]` 等 120 秒超时。修复本地 sau 副本 `uploader/douyin_uploader/main.py`：改为轮询等待标题框与正文框同时可见（上限 120 秒，超时带当前 URL 与可见状态），再调用 `fill_title_and_description()`；不再依赖固定 1 秒。同时在 `social_upload.publish_note()` 给抖音发布命令默认加 `--headed`（与扫码登录一致，避免无头模式被风控导致发布页不渲染；无桌面可设 `DOUYIN_PUBLISH_HEADLESS=1` 退回无头）。sau 其他逻辑未动，CLI 每次发布新起进程自动读取修改，无需重启后端。**注意：这是本地 sau 副本补丁，后续 `git pull` 上游更新会被覆盖，需保留该改动。** 修复前根因日志：`14:06:03` 已进入 post/image，`14:06:04` 开始填标题，之后 120 秒无标题框。

61. **失败信息完整查看/复制 + 抖音标题占位符变更（2026-12-11）**：用户反馈"看不全错误信息，也无法复制"。① 分发表格失败摘要改为可点击，结果弹窗加宽到 960px、表格支持点行/「详情」选中，下方新增完整信息面板：`<pre>` 全文展示、可选中滚动、每行「复制错误信息」，汇总栏「复制全部错误」（失败多条时按内容×账号拼接）。② 14:31 重试后的新错误显示 `标题框可见=False，正文框可见=True`；用真实 cookie 做只读 DOM 诊断（不点发布）确认抖音图文页标题占位符已由「填写作品标题」改为「添加作品标题」（正文框仍是 `div.zone-container[contenteditable="true"]`）。修复：sau 新增 `DOUYIN_TITLE_SELECTOR` 同时匹配两种占位符，等待逻辑与填写逻辑统一使用；等待期间每 10 秒记录 URL/可见状态，超时附页面文案并保存截图到 `logs/douyin_editor_timeout_*.png` 便于下次定位。诊断用的临时 cookie 文件已删除。`npm run build` 通过，`py_compile` 通过。

62. **官网样式固定模板 + 编辑器实时预览（2026-12-11）**：解决"新增资讯要手动套官网样式"的问题。① **正文固定模板** `content.render_site_body()`：后台粘贴的内容（Markdown 或 AI 排版 HTML）自动渲染成与官网已上线资讯同一套结构——首行日期（支持「品牌名 + 日期」）→ `p.article-slogan`、首个正文段 → `p.article-lead`（金边导语）、`#`/`##` → `h2.statement-h2`（章节金线）、`###` → `h3.article-subhead`（金色左边框小标题）、连续图片 → `news-photo-grid` 两列图集（单张 `figure.news-photo`）、末尾固定「返回资讯列表」按钮；已带官网样式的块原样保留不重复加壳，bleach 白名单净化（新增 figure/figcaption/time）。create/update/publish 三处统一改走该渲染器。② **模板补齐**：`generic-news/news_detail.html` 加入官网 16 篇资讯页逐字一致的页内 `<style>` 块（article-slogan/article-subhead/news-photo-grid/info-table/faq 等）并把头图从 `xinjiang-header.webp` 改为 `news-header.webp`——此前后台生成的详情页小标题/图集没有样式，且下次全量重渲染会把手写页的样式抹掉，此改动根治。③ **预览接口**：`POST /api/articles/preview` 按官网模板渲染完整详情页 HTML（不落库不写文件），模板与正文的相对资源路径改写为 `GET /api/articles/preview-file?path=...&t=令牌&tid=平台`（JWT 校验 + 扩展名白名单 + 路径越界防护，未配置官网地址回退 `SITE_SOURCE_DIR`）；两路由必须注册在 `/{article_id}` 之前（否则 int 解析 422）。④ **前端**：编辑器工具栏新增「官网样式预览」抽屉，iframe srcdoc 展示渲染后的官网效果，可随时刷新。⑤ 顺手修复 `tests/conftest.py` 的 `fake_site_root` fixture 缺 `site_name` 导致的既有 IntegrityError。验证：`pytest` **56 项全过**，`npm run build` 通过；真实服务实测预览接口 + Edge headless 截图确认导语金边/章节金线/小标题金边/两列图集/返回按钮与官网一致。**下架逻辑说明**：状态机 `1草稿→2待同步→3已上线`，`4已下架`；下架只把库内状态改 4 并触发部署任务——部署按 status∈{2,3} 全量重渲染品牌资讯模块（列表页/首页资讯区/详情页）整包覆盖，下架文章不在新包里即从官网消失；官网源文件不动，重新发布即恢复上线。

## 实现状态（2026-12-04）

一期代码已落地并通过本机实测：

| 部分 | 位置 | 状态 |
|---|---|---|
| 后端 | `backend/` — FastAPI + SQLAlchemy + APScheduler | 完成，`pytest` **32 项全过**（含多租户作用域、品牌分离、客户成员管理、官网资讯导入、文件权限、知识库、公众号配置与一键发布、抖音图文发布与扫码登录全流程 mock 用例） |
| 前端 | `frontend/` — Vue 3 + Element Plus + md-editor-v3 | 完成，`npm run build` 通过；侧边栏/顶栏/标签页/仪表盘/客户管理/客户详情/资讯管理（内嵌编辑+官网导入）/企业知识库/公众号配置/一键发布（公众号↔抖音图文平台切换）/抖音配置（超管专属，扫码加号+登录态管理）/用户管理/平台设置/文件管理（按平台切换+图片预览）/个人中心；任务分发及其提醒铃铛已移除；会话状态见 `src/store/session.ts` |
| 官网模板 | `backend/app/templates/generic-news/` — 从陇八味提取 | 完成 |
| 本机链路 | SQLite + LocalStorage + LocalDeployTarget | 完成，无需 MySQL/Docker/MinIO/FTP |

**实测结论**：登录 → 新建资讯 → 发布 → `backend/data/deploy-preview/site/` 生成完整静态包；列表页卡片、详情页、首页预览区三处均更新，JSON-LD `ItemList` 与卡片数量一致，危险 HTML 被过滤，跨租户查询为空，FTP 凭据密文无法被其他租户解密。官网导入实测：从 `陇八味官网-新版/news/` 导入 5 篇（状态=已上线，日期/分类/正文齐全）；文件管理列出真实官网目录（about/assets/brochure/css/faq/js/news/stores 等），`brand-logo.png` 在线预览成功。

**12-04 多租户实测**（HTTP 逐项验证）：超管 `GET /api/articles?all=true` 返回各平台资讯并带 `tenant_name`；普通用户跨租户传参返回 403。文件管理 `?tenant_id=1` 显示「陇八味 · 官网站点根目录」，`?tenant_id=2`（未配置地址）明确提示默认目录；陈香贵导入因未配置官网文件地址返回 400。

**12-07 公众号配置与一键发布实测**（HTTP 逐项验证）：旧 `/api/tasks` 返回 404；添加公众号 201 且响应不含任何密钥字段，改名后 `secret_set=true`；陈香贵看不到陇八味公众号（0 条）、普通用户 `all=true` 返回 403、超管跨租户列表带平台名；文章创建成功、封面上传返回 `/files/wechat-covers/1/...`；发布接口用假 AppID 真实调用微信返回 `errcode=40013`，接口仍以结构化结果返回失败原因（成功 0 / 失败 1），证明错误链路可用。pytest 中 3 个 mock 用例覆盖两篇文章 × 两个公众号 = 6 条结果（4 成功、2 因无封面失败）、token 缓存复用与改密钥失效、HTML 危险属性清洗。

**12-07 公众号填写与白名单说明实测**：`npm run build`（vue-tsc + vite）通过；新增弹窗 AppID/AppSecret 初始为空且关闭浏览器自动填充，说明弹窗含微信开发者平台地址、获取路径、出口 IP 获取、生效延迟与 40164/40243/61004 排错入口；发布弹窗公众号选择改为多选下拉，构建同样通过。

**12-07 发布状态与历史实测**：`pytest tests/test_wechat.py` 3 项全过——2 篇成功文章状态 `published`/累计 2 次、无封面文章 `failed`，6 条历史（4 成功 2 失败）且跨租户隔离、普通用户 `all=true` 403；待发布文章 `hard=true` 返回 400，已发布文章物理删除后列表消失但 6 条历史仍带标题快照、关联 ID 置空。前端 `npm run build` 通过。

**12-07 资讯文件真源实测**：`pytest` 28 项全过——导入后列表 `body_md` 为空、详情接口从官网文件读回正文、库内无副本；强制导入保留下架状态；冒烟用例实测草稿发布写出官网 `news/{slug}.html`、静态包三处更新、下架后静态包移除该篇但源文件仍在。`npm run build` 通过；Alembic 两条迁移链可识别。

**12-09 抖音图文发布实测**：`pytest` **36 项全过**（含扫码登录、一键分发到多平台多账号、内容表格 CRUD + 批量发布、未选平台跳过、平台规则校验拦截、正文渲染预览、封面存取回显、租户提交抖音 403）；`npm run build` 通过。外部工具已在本机拉到 `social-auto-upload/` 并用 Python 3.12 建独立 venv 装好依赖与 Chromium；`sau --help`、`sau douyin check`（无 cookie 返回 invalid/退出码 1）、后端 `tool_root/sau_command/run_command` 桥接均实测通过。真实扫码与发布需你在页面上验收，未在本机做真实抖音发布。

### 多租户资讯、平台配置与一键分发

每个租户共享本租户的资讯、发布账号、分发内容和结果。负责人、管理员和编辑可创建资讯、配置账号、扫码和分发。只有负责人和管理员可删除发布账号或资讯草稿。只读成员可浏览本租户的数据。发布时的验证码和二维码由发起分发的操作员处理。平台超管保留跨租户管理权限。

平台超管进入客户系统后，在「官网配置」分配独立的站点目录。没有官网目录时仍可写稿并预览，导入和官网发布需要先配置目录。上传素材经同源 /files/ 路由鉴权，部署时要将该路径和 /api/ 一起反向代理到后端，保持 MinIO 桶私有，禁止直接公开上传目录。各租户的 FTP 凭据和远端目录也应独立。

进入「内容管理 → 平台配置」添加账号，再到「一键分发到多平台」添加内容和选择账号。今日头条保留正文图片位置，共用配图中未插入的图片追加到文末。需要在头条文章中展示的话题请直接写进正文。

外部工具不进主环境，单独放一份：

```bash
# 从 backend/ 目录执行；放到工作空间根目录，和默认配置 SOCIAL_UPLOAD_ROOT=../../social-auto-upload 一致
git clone https://github.com/dreammis/social-auto-upload.git ../../social-auto-upload
cd ../../social-auto-upload

# 本机实测路径：sau 要求 Python 3.10–3.12，不要用系统默认的 3.13；uv 非必需
D:/Python/Python312/python.exe -m venv .venv
.venv/Scripts/python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -e .
cp conf.example.py conf.py
.venv/Scripts/patchright.exe install chromium   # 走官方源；国内镜像常缺新版浏览器包

> Linux 服务器把 `.venv/Scripts` 换成 `.venv/bin`，Python 路径换成服务器上的 3.12。后端会自动探测 `.venv/Scripts/sau.exe` 或 `.venv/bin/sau`，也可用 `SOCIAL_UPLOAD_CMD` 显式指定。

装好后无需手动跑 `sau login`：在「抖音配置」点「添加账号」再点「扫码登录」，后端会后台启动 `sau douyin login`，把二维码推到页面供你扫，成功后 cookie 自动加密入库。也可在添加账号时直接粘贴 Playwright `storage_state` JSON（兜底方式）。cookie 明文不回显、不落库；发布时临时写盘、命令结束删除。

> 注意：这不是官方 API，是浏览器自动化模拟人工发布。平台改版可能导致失败，工具版本建议锁定；抖音图文最多 35 张图、标题最多 20 字，图文流程无短信验证码。

本机启动见 [backend/README.md](backend/README.md)：`PYTHONPATH=. python tools/seed.py` → `PYTHONPATH=. python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`，前端 `npm run dev -- --host 127.0.0.1 --port 5173`。

本地演示数据仅供开发，运行 `python -m tools.seed` 时自行输入初始密码。生产环境使用独立数据库和专用初始化工具。

生产切换按[官网资讯部署说明](backend/README.md#官网资讯上线与下架)迁移工作副本和私有归档，配置 FTP 目标并完成公网验收。生产表结构用 `alembic upgrade head` 迁移。

62. **抖音发布验证码人工等待 + 发布超时诊断（2026-12-11）**：用户授权真实发布验证（定时发布可取消）。真实跑通发现 sau 发布循环是 `while True` 无上限，抖音在点发布时弹短信二次验证挡住按钮，sau 每 30 秒重试、永远卡住。修复本地 sau 副本 `uploader/douyin_uploader/main.py`：① 发布点击加超时上限（默认 90s，可用 `DOUYIN_PUBLISH_CLICK_TIMEOUT` 调）；② 检测页面验证码弹窗（"接收短信验证码"/"获取验证码"/"使用原设备扫码" + 输入框可见），命中时**暂停发布、窗口置前、日志提示人工输入**，等弹窗消失后自动继续（独立等待上限 300s，`DOUYIN_VERIFY_WAIT_TIMEOUT` 可调），并留截图 `logs/douyin_verify_wait_*.png`；③ 有头发布加 `--window-size/--window-position` + 每次点击前 `bring_to_front()`；④ 超时附页面文案 + 截图 `logs/douyin_publish_timeout_*.png`。后端 `distributeApi.run` 单独放宽超时到 900s（全局 30s 会掐断等待），分发时前端显示常驻提示告知可能需在弹窗输验证码。验证：真实发布中 14:51:44 检测到验证码并暂停、14:55:39 用户输完后自动继续，**但后续点发布仍超时**（页面/浏览器被关闭，报错截图失败）——根因待查。关于"是否每次都要验证码"：当前每次发布都新起临时浏览器 profile，硬件指纹每次变化，抖音风控判为新设备，故每次都会弹；要免除需改固定 profile（未做）。**注意：sau 为本地副本补丁，`git pull` 会被覆盖。**

63. **多平台账号配置入口（2026-12-11）**：用户要求"抖音先放一下，其他平台都加到页面上，填完账号信息后再尝试发布"。① 后端 `social_upload.py` 泛化：新增 `PLATFORMS` 注册表（16 个平台，含 label/kind/prefix/cli），`cookie_file`/`qrcode_files`/`generate_local_key`/`stage_cookie`/`capture_cookie`/`clear_cookie_file`/`current_qrcode`/`validate_cookie_json`/`check_account`/`publish_note` 全部按 platform 走（默认 douyin 向后兼容）；cookie 路径为 `cookies/{cli}_{account_key}.json`，二维码 glob 覆盖各平台 suffix。登录：`_login_command` 对抖音用自研脚本、其余平台用 sau 原生 `{cli} login --account --headed`；`validate_cookie_json` 的 sessionid 强校验仅对抖音生效。`publish_note` 对 video/article 平台返回明确提示"仅支持视频/文章发布，当前图文内容暂不适用"，不误发。② `social.py` 账号列表支持 `?platform=` 过滤，创建接收 `platform` 并生成对应前缀账号标识；`SocialAccountCreate` DTO 加 platform。③ 前端新增 `SocialAccountView.vue` 通用组件（扫码登录/二维码轮询/检查/cookie 上传，platform 作 prop），`PlatformConfigView.vue` 改为 17 个 tab（公众号专用 + 抖音专用 + 15 个通用），用 `type="border-card"` 容纳多 tab；`socialApi.accounts` 类型加 platform。**发布范围**：本次只做账号与登录态配置入口；一键分发仍只支持公众号/抖音（未改 distribute，避免回归），图文平台（小红书/快手）后续接入即可发布。验证：`pytest` **43 项全过**（新增多平台 cookie 路径/平台过滤/check CLI/视频平台提示 3 项），`npm run build` 通过，后端已重启，`/api/social/accounts?platform=xiaohongshu` 过滤正常。

64. **登录方式按平台区分 + 账密类登录修复（2026-12-11）**：用户问"各平台登录方式是什么、怎么验证"，并把第一批收敛到国内平台（小红书/知乎/视频号；今日头条 sau 不支持，排除）。核对 sau 源码发现两个会导致验证失败的问题：① 知乎/雪球/B站的 `login` 子命令不接受 `--headed/--headless`，后端 `_login_command` 却给所有平台都追加，登录会直接报 `unrecognized arguments`；② 知乎/雪球/大鱼号/FB/IG/YouTube 是**账号密码登录**（sau 在可见 Chrome 里手输，不落二维码 PNG），但前端通用组件按扫码设计，会永远卡在"二维码生成中…"。修复：后端新增 `LOGIN_KIND`（qrcode/manual/terminal）与 `LOGIN_NO_HEADED_FLAG`，`_login_command` 对账密/终端类不追加 headed 参数，`login_status` 返回 `login_kind` + 对应文案；前端 `SocialAccountView.vue` 按 login_kind 区分：扫码类显示二维码，账密类提示"去弹出的 Chrome 窗口输账号密码/验证码"，终端类给出本地 `sau ... login` 命令，按钮/文案同步。"检查"按钮与登录态判定不变。验证：`pytest` **45 项全过**（新增登录参数兼容 + login_kind 返回 2 项），`npm run build` 通过，后端已重启。

65. **通用账号组件补「添加账号」按钮 + 删除国外平台 tab（2026-12-11）**：用户反馈"怎么都没有添加账号"——根因是 `SocialAccountView.vue` 通用组件只写了 `openCreate()` 函数，模板里漏绑按钮，所有非抖音社交平台的 tab 里都没有添加入口。补上与抖音组件一致的工具条（标题 + 「添加账号」按钮，`canEdit` 控制）。同时按用户要求第一批只保留国内平台，从 `PlatformConfigView.vue` 移除 Facebook / Facebook 主页 / Instagram / YouTube 四个 tab（后端 `PLATFORMS` 保留定义，后续开放零成本）。`npm run build` 通过，dev server 热更新生效。

66. **添加账号表单按平台登录方式差异化（2026-12-11）**：用户提出"要按不同平台要求实现，不能通用"。分层处理：账号管理外壳（列表/增删/检查）各平台一致属合理通用；**登录流程**已按平台分扫码/账密/终端三类（UI 全不同）；本次把**添加表单**也按登录方式差异化——扫码类把"cookie JSON 导入"收进默认折叠的「高级选项」（登录态由扫码自动获取，手动导 cookie 是兜底），账密类（知乎/雪球等）和终端类（B站）直接隐藏 cookie 项，改为提示"凭据无法手动填写、保存后点登录在弹窗/终端自动获取"。`npm run build` 通过，热更新生效。

67. **一键分发开放全部平台 + 视频号登录态丢失修复（2026-12-11）**：① 用户反馈视频号扫码成功但页面二维码不消失——查 sau 日志确认扫码成功、cookie 有效、二维码已清理，但 `cookies/tencent_*.json` 不存在且库中 `cookie_set=false`。根因：sau 各平台登录收尾普遍存在 `browser.close()` 卡死，进程在写完 storage_state 后挂住，后端 180 秒超时 kill 后 `_login_worker` 异常分支**把已落盘的 cookie 文件也删了**。修复：异常分支先检查 cookie 文件是否已落盘且校验通过，通过则采纳为成功；`LOGIN_TIMEOUT` 180→240s。② 分发 targets 从 wechat/douyin 放开到全部平台：`DistributeTargetIn` 放开 platform；`split_targets` 返回 `{platform: [account_id]}`；`_dispatch` 泛化为图文平台（抖音/小红书/快手走 `publish_note`，小红书标题≤20、话题≤10）+ 视频/文章平台返回明确失败"该平台仅支持视频/文章发布，当前图文内容暂不适用"；`SocialPublishLog` 加 `platform` 列（迁移 `20261211_publish_log_platform`）。③ 前端 `DistributeView` 泛化重构：平台下拉分三组（内容平台/图文平台/视频文章平台），账号卡片按平台动态渲染（`socialAccounts` 按 platform 分组），定时对所选图文平台统一生效。④ 平台扩展字段落地：`ACCOUNT_EXTRA_FIELDS` 定义雪球/大鱼号 `expected_name`（期望昵称，登录时 `--expected-name` 校验防登错号），`SocialAccount.extra_json` 列（迁移 `20261211_social_extra_json`），DTO `extra` 白名单过滤，前端表单按平台渲染。⑤ 测试自包含化：官网 import-site/file-manager/smoke 测试此前依赖工作区真实「陇八味官网」目录，该目录被外部改动（gaokao-free-noodles.html 丢失无 git）导致全挂——conftest 新增 `fake_site_root` fixture 在临时目录生成最小站点（news 详情/列表 + assets + 首页），4 个测试改用，不再读写真实官网。验证：`pytest` **56 项全过**，`npm run build` 通过，前后端已重启。修复期间发现 alembic 多 head（手动迁移历史未 stamp），`stamp 20261209_distribute_cover` 后补齐。
