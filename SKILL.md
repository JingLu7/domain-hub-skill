---
name: domain-hub-skill
description: 领域信息站一键搭建：给一句领域口味（如"具身智能"），完成信息源发现→核实→离线转换→Docker Compose 独立部署→采集→整理上架→LAN 只读发布的全闭环。以 Docker Compose 交付，模型调用默认全关，公开面只展示真实采集+整理过的条目。当用户要求"搭一个 XX 领域的信息站/日报站"、"把领域信息源部署成网站"时使用。
---

# domain-hub-skill — 领域信息站搭建

面向全新执行 Agent：用户只给一句领域口味（如"具身智能"、"黄金投资"），你独立把它变成一个可运行的领域信息站。交付形态是 **Docker Compose 独立实例**：一个实例 = 一个独立站点（独立 compose project、独立数据库卷、独立随机密钥），与宿主上任何已有部署零交集。

## 铁律（违反即事故）

1. **不编造证据**：公开面上的每一条都必须是真实采集到的文章；整理只改标题/摘要/理由（执行 Agent 依据真实原文编辑），**无模型不捏造评分**（score 保持 NULL，也不得"生成"评分），**不得声称整理是模型做的或反之**。执行 Agent 的编辑如实记为"执行方编辑"：审计标记（`human-curated`）记录的是"非模型生成、由执行方编辑"这一事实，**不要**把它改标成"模型分析"，也**不要**因为操作者是 Agent 就另造一种"AI 生成"标记——一条编辑只有一种真实来源，如实记一种；actor 字段写实际执行者，不写"human-editor"之类的占位。
2. **模型默认全关**：`MODEL_CALLS_ENABLED=false`，不调用任何模型接口、不外发、不接 Google News（除非用户明确授权代理且可达）、不 push。
3. **隔离**：不读不写任何既有 `.env`/凭据；不挂 Docker socket、不用 host 网络、不加特权、不共享旧卷；不动宿主上已运行的服务与生产；实例密钥只存 `instances/<name>/env`（0600，不入库）。
4. **LAN 只读**：对外暴露只走只读网关（仅 GET/HEAD 前台）；管理后台 `/admin` 与一切写 API 只绑宿主回环，绝不直通局域网。
5. **内存紧张**：不起大构建、不并发重任务；默认复用已缓存镜像，不需要时 `up.sh --down`（卷保留）。

## 流程总览

```
一句领域口味
  → ① 领域信息源发现（domain-scout-skill 或手工通道，见下）
  → ② 同批核实（逐源证据：feedUrl、首样、时间、正文状态）
  → ③ 离线转换 skills/aihot-migrate（report+verified → sources.json，不联网）
  → ④ 部署 deploy/core（new-instance.sh → up.sh，Docker Compose 独立实例）
  → ⑤ 采集 scripts/collect-now.sh（唯一采集入口，只访公开 RSS）
  → ⑥ 整理上架 scripts/curate.sh（执行 Agent 读真实原文后编辑，走官方发布管线）
  → ⑦ 验证 scripts/verify-site.sh（HTTP + 数据库门槛对照 + LAN 隔离检查）
  → ⑧ LAN 只读发布（gateway 仅 GET/HEAD；管理仅回环）
```

## ① 信息源发现：调用通用 domain-scout-skill

通用发现能力在 **JingLu7/domain-scout-skill**（https://github.com/JingLu7/domain-scout-skill ）。核实到的实际调用方式（2026-12-31 实核）：

- **宿主已安装路径**：本机的 domain-scout-skill 工作副本（git remote 为
  JingLu7/domain-scout-skill 的仓库内 `skill/domain-scout/` 目录，当前 HEAD `3bf974c`）。
  它是**目录形态的 skill**（SKILL.md + references/schemas + scripts），不是可执行 CLI：
  调用方式 = 执行 Agent 读它的 `SKILL.md` 并按其流程执行（Planner 拆解 → 六 worker 并行
  → 聚合出自查报告）。
- **版本固定**：复跑/移交时以 `git -C <该仓根目录> log --oneline -1 -- skill/domain-scout`
  记录 commit；换机器时用 codeload 干净归档
  （`https://codeload.github.com/JingLu7/domain-scout-skill/tar.gz/<commit>`）+ sha256 校验，
  **不建绝对软链**（全程复制）。
- **缺位时**（宿主没有该 skill）：按下方「领域探索规则」手工准备报告，走同样的人工输入通道；**不得硬编码技术六路**——板块与检索式由领域现场决定。

产物：`source-maps/<domain-slug>.json`（report）+ 同批核实证据。

### 领域探索规则（domain-scout 缺位时的手工通道）

1. 拆解领域：中英文关键词矩阵（各 ≥3）、细分方向（≥2）、研究边界（含/不含）、学术/产业权重。
2. 按领域性质选板块（不固定六路）：常见如学术论文/数据集/人物/资讯/开源/产业，也可只有"官方公告 + 行业媒体"两路；宁缺毋滥。
3. **公开原生 RSS 优先**：每个候选源给出可持续追踪入口（feed URL 优先）；无法核实 feedUrl 的记为待验，不编造。
4. 每个源附：推荐理由、1–2 条真实内容样例（实抓，不虚构）、可达性状态（未找到/未验证/不适用三分，403/429/登录墙不得判"不存在"）。
5. **按需路由 deploy/sources/**：无原生 RSS 的站点可按 `deploy/sources/README.md` 起 web2rss（通用网页→RSS，refresh 轨）或 we-mp-rss（微信公众号，需人工扫码授权；**默认从 JingLu7 fork 固定版本构建**，上游镜像仅备选）；两者默认不启用、不占宿主端口。**Google News 仅在其可达且用户明确授权代理时才允许**，默认不接。
6. **明确手工输入通道**：用户直接给源列表也可以——按 `skills/aihot-migrate/references/input-contract.md` 第 2 节手工写 report.json（结构同 Scout 报告即可），进入同一转换流程。

## ② 同批核实

report 只是候选。上架前逐源核实（执行 Agent 实抓或核实方书面确认）：run_id/domain 与 report 一致、scope_checked/investigation_allowed/write_authorized 表态、每源 target_snapshot 哈希、selected 三态、freshness（发布方时间+参考时点+依据）、六项证据（结构化身份、可读地址、读取环境、时间、首样、正文状态）。**未实测不得标"已核实"**；证据缺失只产生待验。全文见 `skills/aihot-migrate/references/input-contract.md`。

## ③④⑤⑥⑦⑧ 部署闭环（命令都在仓库根执行）

```bash
# ③ 离线转换（不联网）：report.json + verified.json → sources.json + audit.json
python3 skills/aihot-migrate/scripts/convert.py <report.json> <verified.json> --out <新目录>
#    零合格源不产 sources.json；audit.json 记录逐项去向与输入摘要。

# ④ 新建实例 + 启动（默认复用缓存镜像 aihot-app:latest；web 只绑 127.0.0.1）
deploy/core/new-instance.sh --name mysite --domain-config mysite.site.json \
  --sources <转换产物>/sources.json --port 3210
deploy/core/up.sh --name mysite

# ⑤ 显式单次采集（唯一采集入口；只访配置的公开 RSS，零外呼模型）
scripts/collect-now.sh --name mysite

# ⑥ 看真实已采集文章 → 执行 Agent 依据原文编辑整理文件 → 上架（官方发布管线）
scripts/list-unread.sh --name mysite --limit 50
scripts/curate.sh --name mysite --curation curated.json
#    curate.sh 把整理脚本复制进容器 /app/apps/api/（workspace 内，@aihot/* 才能解析），
#    文件名带 PID 唯一化，EXIT trap 无论成败都清理；不要在容器 /tmp 下直接 node 执行它。

# ⑦ 验证（含 LAN 网关隔离检查：管理/写路径必须 403/405）
scripts/verify-site.sh --name mysite

# 停止（卷保留）
deploy/core/up.sh --name mysite --down
```

合成可复跑样例（纯虚构、不触网）：`skills/aihot-migrate/examples/report.demo.json` + `verified.demo.json`，convert.py 重跑产物逐字节一致；离线回归 `python3 -B -m unittest discover -s skills/aihot-migrate/tests`（79 例）。

### 冷启动、镜像缓存与代理（换机器/首次运行时）

- **镜像缓存优先**：`new-instance.sh`/`up.sh` 默认只用本机已缓存的 `aihot-app:latest`，不拉取不构建。新机器没有缓存时先 `deploy/core/build-image.sh`（从干净 `git archive` 固定版本构建，需 Node 与 npm 源；国内可 `--npm-registry https://registry.npmmirror.com`）。构建占内存，内存紧张宿主先用缓存镜像跑通再重建。
- **db/nginx 镜像**：实例还需 `postgres:17-alpine` 与 `nginx:1.29-alpine`（compose 里可用 `NGINX_IMAGE` 环境变量改指本机已有等价镜像）；都缺失时才拉取，拉取失败见下条代理提示。
- **代理纪律**：GitHub 直连不畅时，先验证 `192.168.150.42:7897` 可用（`curl -x http://192.168.150.42:7897 -sI https://github.com`），可用则**仅对公开依赖下载**临时注入（`export https_proxy=...` 仅包一条命令，或 curl `--proxy`），**不改全局代理、不写进任何 env/compose 文件**；实例容器内采集默认直连信源域名，不走代理（确有需要再按实例单独配置并记录）。
- **下载落点**：一切下载/缓存放 `/data` 下目录，动手前 `df -h /` 确认系统盘余量（本机根分区曾被写满）。

### 默认镜像的品牌限制（如实）

缓存镜像 `aihot-app:latest` 内是上游默认站名/行业词（MyHOT 文案）。`--domain-config` 的 name/subject 只影响 site.json 副本与网关标题，**不会**改写页面内文案；要真正换品牌需改 `site/site.ts` 后 `build-image.sh` 重建。默认实例先以"默认文案 + 独立域名端口 + 网关品牌标题"运行，这是已知限制不是故障。

## LAN 只读发布（隔离设计，勿绕过）

- `new-instance.sh` 默认探测本机 LAN IPv4 并生成 `gateway.conf` + compose `gateway` 服务（复用已有 nginx 镜像，64Mi/0.25CPU，no-new-privileges）：
  - **web 只绑 `127.0.0.1:<port>`**：`/admin`、`/api/admin/*`、`/api/auth/*`、`/api/ingest/*` 仅本机可达；
  - **gateway 只绑 `<LAN_ADDR>:<port+1000>`**：仅放行局域网段、仅 GET/HEAD、仅前台与只读接口（`/`、`/all`、`/items/*`、`/feed*.xml`、`/api/site/*`、`/api/v1/*`、静态资源）；`/admin*`、`/api/admin|auth|ingest|mcp|feedback|media|agent*` 一律 403，非 GET/HEAD 一律 405；
  - 网关标题带站点品牌+领域（site.json 的 name+subject），LAN 上可识别。
- 不想要网关：`--no-lan-gateway`（仅回环）。api(3001)/db(5432) 任何情况下不发布宿主端口。
- `verify-site.sh` 会对网关做隔离实测（管理路径须 403/405、写方法须 405），不通过即 FAIL。

## 输入文件格式

见 `deploy/core/README.md`「输入文件格式」：site.json（name/subject 必填）、sources.json（AIHOT industry 同格式）、curated.json（actor + items，score 默认 null 不造假）。

## 时效性判定（不内置阈值，缺失≠旧闻）

- 新鲜/过期由**核实方**按该源时效语义判定并写明依据（日更媒体 vs 年更存档不同）；脚本与平台都**不内置统一天数阈值**。
- **发布时间缺失不等于旧闻**：feed 条目无 pubDate（如 GitHub releases.atom）时 `published_at` 为 NULL，发布管线按平台规则处理（不进公开时间线、详情页仍可达）——这是"无法判定时间"而非"判定为旧"；不得据此把源判死或把条目当过期丢弃，也不得拿抓取时间冒充发布时间。
- 采集到的旧文章（发现时间距发布 >48h）按归档处理、不算"今日新闻"，仅影响时间线排序展示，不影响详情页与整理。

## 边界与未验项（如实）

- 本 skill 交付时**未启动真实站点**：compose 语法、镜像入口、convert/回归、网关隔离行为（mock 上游实测 403/405/200）已离线/合成验证；真实 RSS 采集、curate 上架、verify 全链路属上线待做（清单见 `deploy/core/README.md`）。
- 站名/行业词真正换掉需改 `site/site.ts` 后 `build-image.sh` 重建（默认实例先用镜像内默认文案 + 独立域名端口运行；网关标题已带领域标识）。
- 模型关闭期间公开面只显示整理过的条目（带"整理"审计标记，记录实际执行者）；这是设计行为，不是故障。