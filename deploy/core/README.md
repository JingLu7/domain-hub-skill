# deploy/core — 独立 AIHOT 领域站部署（hub/mvp 核心 A）

一个实例 = 一个独立的 AIHOT 站点：独立 compose project、独立数据库卷、独立随机密钥，
与本机已运行的 AIHOT 生产部署（`aihot` project、3000/3100 端口、`aihot_*` 卷）完全隔离，
互不影响。重跑脚本不清库、不覆盖已有信源。

## 前置事实（本机实测，2026-12-31）

- **缓存镜像 `aihot-app:latest`**（sha256:5f218b5457a6，2026-11-16 构建）：
  - 入口与上游一致：`node apps/web/server.ts`（web）、`apps/api/src/main.ts`（api）、
    `apps/worker/src/main.ts`（worker）、`scripts/migrate.ts`+`scripts/seed.ts`（setup）。
  - 基于 node:24-trixie，`USER node`，EXPOSE 3000；web 构建产物 `apps/web/build/` 已在镜像内。
  - **与干净提交 a040b22 的差异**（逐文件 md5 比对）：`config.ts`/`llm.ts`/`analyze.ts` 多了
    LLM 超时与 /no_think 开关、`site.ts` 带一份 directFetchHosts 直连名单；**不含**未提交的
    gnews 采集代码（`sources/gnews.ts` 不存在），镜像内无 `.env`、无凭据、env 干净。
  - 结论：可安全只读复用（不挂载其容器、卷、密钥）。若要严格等于 a040b22，用
    `build-image.sh` 从 `git archive a040b22` 重建（干净导出，脏文件不会进入）。
- **公开展示的真实门槛**（`packages/backend/src/publication/scope.ts`、`rules.ts`、
  `industry/selection.ts`，a040b22 源码核实）：
  - 首页/精选时间线：`publications.visibility='public' AND selected AND visible_after <= now()`；
  - `/all` 全部动态：`visibility='public' AND eligible`，且浏览模式还要 `score IS NULL OR score >= 40`
    （browseFloor；**没评过分的照常显示**，评分为 NULL 不会挡住展示）；
  - `eligible` 需要：信源 `participation_mode='editorial'`、判定 `relevance='pass'`、有标题、
    有摘要（或原帖正文）。**入库 ≠ 可见**：模型关闭时采集入库的文章没有分析行，
    `relevance` 为空 → 不进任何公开列表，只存在于后台待处理队列。这正是本部署的默认状态。
  - 条目详情页：任何未撤回的 editorial 信源条目都有页面（`hasItemPage`），默认 noindex。
- **模型调用默认全关**：`MODEL_CALLS_ENABLED=false` 时 `chatJson` 抛 `ModelUnavailableError`
  （failureKind="off"），分析任务按退避等待、不外呼、不计费；采集排程在 `COLLECT_ENABLED=false`
  时完全不注册。飞书/钉钉推送、IndexNow、百度推送、备份、告警外发全部默认关闭。
- 数据库 schema：`analyses.origin` 允许 `'rule'`（0001_core.sql），人工整理走这条真实路径，
  不伪造模型输出；`editorial_overrides` 是官方的人工修正表，发布管线原生读取。

## 命令

所有命令在仓库根目录执行。实例目录 `instances/<name>/` 已加入 `.gitignore`（含 0600 密钥）。

```bash
# 1. 新建实例（生成 compose.yml、env[0600]、site.json、sources.json、instance.json、gateway.conf）
#    web 只绑 127.0.0.1:<port>；默认探测本机 LAN IPv4 生成只读网关（<LAN地址>:<port+1000>）。
#    仅回环访问加 --no-lan-gateway；指定网关地址加 --lan-addr ADDR。
deploy/core/new-instance.sh --name mysite --domain-config mysite.site.json \
  --sources mysite.sources.json --port 3210

# 2. 启动（离线校验 compose config → 核查镜像/端口/权限 → up -d）
deploy/core/up.sh --name mysite

# 3. 显式单次采集（唯一采集入口；worker 不自动采集）
scripts/collect-now.sh --name mysite                 # 全部信源
scripts/collect-now.sh --name mysite rss-example     # 指定信源

# 4. 查看已采集、尚未公开的真实文章（只读，给执行 Agent 读原文用）
scripts/list-unread.sh --name mysite --limit 50

# 5. 人工整理上架（执行 Agent 依据真实原文手工编辑标题/摘要/理由，走官方发布管线）
scripts/curate.sh --name mysite --curation curated.json

# 6. 验证公共面（HTTP + 数据库门槛计数对照 + LAN 网关隔离检查）
scripts/verify-site.sh --name mysite

# 停止（保留数据卷）
deploy/core/up.sh --name mysite --down

# 可选：从干净固定版本重建镜像（默认不建，直接用缓存镜像）
deploy/core/build-image.sh --rev a040b22 --tag aihot-app:hub-mvp
```

## LAN 只读发布（隔离设计）

管理后台与写 API **绝不直通局域网**：

- **web 只绑 `127.0.0.1:<port>`**：`/admin`、`/api/admin/*`、`/api/auth/*`、`/api/ingest/*`
  仅本机回环可达（管理员在宿主本机浏览器用 `/admin` + env 里的 ADMIN_PASSWORD 登录）。
- **gateway（可选，默认生成）**：复用已有 `nginx:1.29-alpine` 镜像（64Mi/0.25CPU/64pids，
  no-new-privileges，配置只读挂载，无 Docker socket/无特权/无共享卷），只绑
  `<LAN_ADDR>:<port+1000>`：
  - 仅局域网段（192.168/16、10/8、172.16-31/12）与回环可访问，其余 403；
  - 仅 GET/HEAD，其余方法一律 405（管理登录表单 POST /api/auth/password 因此无法在 LAN 使用）；
  - `/admin*`、`/api/admin|auth|ingest|mcp|feedback|media|agent*` 一律 403，不透传上游；
  - 放行前台与只读接口：`/`、`/all`、`/items/*`、`/feed*.xml`、`/api/site/*`、`/api/v1/*`、
    `/api/health`、静态资源；
  - 网关健康检查 `/gateway-healthz` 返回站点标题（site.json 的 name+subject，品牌+领域可识别）。
- api(3001)/db(5432) 任何情况下不发布宿主端口。
- `scripts/verify-site.sh` 对网关做隔离实测（管理路径须 403/405、写方法须 405、前台须 200）。

### 输入文件格式

**--domain-config**（站点领域配置 JSON；站名与行业词必填，其余字段对照上游 `site/site.ts`
的 `SITE` 常量，由执行 Agent 后续映射进源码再重建镜像时生效）：

```json
{ "name": "站名", "subject": "行业词", "description": "一句话介绍（选填）" }
```

**--sources**（转换后的信源表，与上游 `industry/sources.json` 完全同格式）：

```json
{ "sources": [ { "id": "rss-xxx", "name": "…", "kind": "rss",
    "config": { "feedUrl": "https://…" }, "tier": "T2",
    "participation_mode": "editorial", "interval_minutes": 120,
    "site_fulltext": false, "syndicate_fulltext": false } ] }
```

脚本校验：id 匹配 `^[a-z0-9][a-z0-9-]{2,79}$` 且不重复、kind 合法、config 为对象、
participation_mode ∈ editorial/hot_signal/isolated。setup 容器把这份文件只读挂到
`/app/industry/sources.json`，`scripts/seed.ts` 只增不改（重跑安全）。

**--curation**（人工整理文件；`scripts/curate.sh` 的输入）：

```json
{ "actor": "editor-name",
  "items": [ { "articleId": "…", "url": "…（二选一）",
      "title": "人工编辑的中文标题", "summary": "人工编辑的摘要",
      "reason": "人工整理：…（入选必填，说明为什么值得看）",
      "category": "ai-models|ai-products|industry|paper|tip|opinion",
      "tags": ["…"], "selected": true, "score": null } ] }
```

`score` 默认 null（页面不显示评分，**不造假评分**）；只有整理者明确给出 0–100 的数才写入。
每条整理都会写 `analyses(origin='rule')` + `editorial_overrides` + `audit_log`，
标记 `human-curated`，审计可查“谁、何时、整理了哪篇、为什么”。

## 实际接口与限制

- **对外端口**：web 绑 `127.0.0.1:<port>`（默认 3210，`--port` 可改，运行前查空闲），
  本机访问 `http://localhost:<port>`，后台在 `/admin`（密码在 `instances/<name>/env` 的
  `ADMIN_PASSWORD`，0600）。LAN 只读网关（如生成）绑 `<LAN_ADDR>:<port+1000>`，仅前台只读。
  api（3001）与 db（5432）只在 compose 内部网络，不发布端口。
- **公开接口**（与上游一致）：`/api/site/timeline|pool|items/:id`、`/api/v1/items`、
  `/feed.xml`（精选）、`/feed/all.xml`（全部）、`/feed/daily|weekly|monthly.xml`、MCP、llms.txt。
- **默认关闭**：模型调用、自动采集、全部排程采集、飞书/钉钉内容推送、内部告警外发、
  IndexNow、百度推送、WeChat/Dajiala、备份。采集只有 `collect-now.sh`（或后台“立即采集”，
  需登录）这一条显式路径；采集会真实访问配置的公开 RSS（这是设计内的出站，仅限信源域名）。
- **资源限制**：web/api/worker 各 512Mi/1CPU/256pids，db 384Mi/0.5CPU/128pids。
  内存紧张的机器上四容器合计峰值约 2GiB，起停很快；不需要时 `up.sh --down`（卷保留）。
- **限制**：
  - 镜像是 node 直接跑 TS（上游同款），无独立构建步骤；站名/行业词想真正换掉，需要改
    `site/site.ts` 后用 `build-image.sh` 重建（当前实例先用默认 MyHOT 文案 + 独立域名端口运行）。
  - 模型关闭时，采集入库的文章停在“待分析”（processing_state=new，按退避重试但每次都在
    调用前被拒，零外呼零费用）。公开上架的两条正路：① 人工整理（curate.sh，立即可见）；
    ② 以后显式打开 `MODEL_CALLS_ENABLED=true` 并配置模型（本部署默认不做）。
  - 采集到的旧文章（发现时间距发布 >48h）按归档处理，不算“今日新闻”；首次导入每信源
    默认最多 30 条（`_aihot.initialBackfillLimit`）。
  - 降级说明：本部署**保留真实 AIHOT 全栈**（真实前端、真实数据库、真实发布管线），
    不需要只读降级入口；模型关闭期间“未整理内容”只存在于后台，公开面只显示人工整理过的
    真实条目，且每条带“人工整理”审计标记。

## 验证清单（离线已做 / 上线待做）

离线（本次交付已完成）：
- [x] `docker compose config --quiet` 通过（带 `--env-file env` 插值校验，见 up.sh 第 4 步）。
- [x] 渲染结果核对：无 `container_name`；project/network/volume 均带实例名前缀；
      db 不发布端口；web 仅发布 `"127.0.0.1:<port>:3000"`；gateway 仅发布
      `"<LAN_ADDR>:<port+1000>:8080"`；bind mount 只有只读的 sources.json 与 gateway.conf。
- [x] 与现有 `aihot` project 的容器、卷、网络零交集（名字前缀不同，脚本创建前查重）。
- [x] 镜像安全核查：无 gnews 未提交代码、无 .env、env 无密钥、web 构建产物在位。
- [x] LAN 网关隔离行为（mock 上游实测）：GET 前台/RSS 200；`/admin*`、`/api/admin|auth*` 403；
      POST/PUT/DELETE/PATCH（含 `/api/auth/password`）405；`/gateway-healthz` 200 带站点标题。

上线待做（真实部署时，由执行 Agent 执行）：
- [ ] `up.sh` 后 `verify-site.sh`：health/home/all/admin/feed 全 200，LAN 隔离项全过。
- [ ] `collect-now.sh` 采一个真实公开 RSS → `list-unread.sh` 能看到真实文章。
- [ ] `curate.sh` 整理 1–3 条 → 首页 `/` 与 `/feed.xml` 出现该条，`/items/<id>` 可点击，
      原文链接可跳转；后台“内容”页可见“人工整理”原因。
- [ ] 重跑 `up.sh`（不 --down）：数据仍在、信源不重复导入、页面正常。
- [ ] 确认 `aihot`（生产）容器与卷全程未受影响。
