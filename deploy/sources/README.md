# deploy/sources —— web2rss / we-mp-rss 可选 Docker Compose 适配

本目录为 [JingLu7/web2rss](https://github.com/JingLu7/web2rss) 与
[JingLu7/we-mp-rss](https://github.com/JingLu7/we-mp-rss) 提供**独立、可选**的
Docker Compose 部署适配。两个服务都藏在 compose profile 后面,**默认不启用、
不占宿主端口、不挂载任何既有目录**。

> ⚠️ 本目录所有文件均为**静态适配 + 离线校验**产物:
> - 已在本地完成 `docker compose config` 语法渲染校验与源码只读核查;
> - **未拉取过任何大镜像、未构建过任何镜像、未启动过任何服务、未做过端到端实跑**;
> - 「真实限制」一节如实列出未经实跑验证的部分,勿当作已验证清单。

---

## 目录结构

```
deploy/sources/
├── README.md                    # 本文件
├── prepare.sh                   # 统一准备脚本(下载/校验/生成配置/授权门控)
├── .gitignore                   # 忽略 .cache/、.env、授权标记
├── web2rss/
│   ├── Dockerfile               # 项目侧自建镜像(上游仓库无 Dockerfile)
│   └── docker-compose.yaml      # api / worker 两个 profile
└── we-mp-rss/
    └── docker-compose.yaml      # wemp profile(授权门控)
```

---

## 固定版本(钉死,改动须同步更新 prepare.sh 校验和)

| 项目 | 仓库 | commit | 日期 | 来源 |
|---|---|---|---|---|
| web2rss | JingLu7/web2rss | `dd11f9f9f68b7cd0412b46283d26f7778bf0ee02` | 2026-12-28 | codeload 干净归档(sha256 见 prepare.sh) |
| we-mp-rss | JingLu7/we-mp-rss | `5011c08b7c7e038d0fd3fb244ecaf3dede983bdf` | 2026-12-21 | codeload 干净归档(默认部署构建源) |

we-mp-rss **默认部署 = 从 JingLu7 fork 固定 commit `5011c08b` 构建**(2026-12-31
修订):fork 自带 Dockerfile,按其真实构建依赖构建——基础镜像
`ghcr.io/rachelos/base-full:latest`(浮动 tag,未钉 digest)+ `install.sh` 建
venv、pip 清华源装 `requirements.txt`、playwright webkit/chromium 浏览器;
构建上下文 = `prepare.sh we-mp-rss` 解出的 `.cache/` 源码树,项目侧不另造
Dockerfile。构建产物 tag `we-mp-rss-sources:5011c08`。
**备选**:上游镜像 `ghcr.io/rachelos/we-mp-rss:1.4.5`(固定 tag,已核实 ghcr
存在 `latest/1.3.8/1.4.5/beta`),仅当 fork 构建不可行(基础镜像拉不到/构建
失败)且接受"非 fork 代码"时,用 `--profile wemp-upstream` 显式启用;两个
profile 互斥,勿同时 up。fork commit `5011c08b` 的 Dockerfile/compose/入口/
依赖已只读核对,与上游 `1.4.5` 的差异见「真实限制」。

---

## 全部命令

所有命令在 `deploy/sources/` 目录下执行。

### 1. 准备源码与配置

```bash
# 拉取 web2rss 固定 commit 干净归档 + 解包 + 复制 Dockerfile 进构建上下文
./prepare.sh web2rss

# 拉取 we-mp-rss fork 固定 commit 干净归档并解包(默认部署=从 fork 构建,上下文就绪)
./prepare.sh we-mp-rss

# 生成随机 secret 与管理员密码到 .env(已存在则拒绝覆盖)
./prepare.sh secrets
```

### 2. 与独立 AIHOT 实例互通(可选)

```bash
# 检查/创建互通网络(默认名 aihot-net)
./prepare.sh network
# 或指定网络名
./prepare.sh network my-aihot-net
```

互通方式二选一(见 compose 内 `aihot-net` 注释):
- 把 compose 的 `aihot-net` 改为 `external: true` + `name: <网络名>`,让本 profile
  与独立 AIHOT 实例加入同一 docker 网络,之后以**容器名/服务名**(私网 DNS)互访,
  如 `http://aihot:8080`;
- 或独立 AIHOT 实例已在本机某端口,直接以 `127.0.0.1:<port>` / 宿主内网 IP 访问
  (无需共享网络,但要求两容器网络可达)。

### 3. we-mp-rss 授权门控(必须,未授权不启动)

```bash
# 交互确认后写入授权标记(输入 yes 才写;未确认拒写)
./prepare.sh authorize-we-mp-rss

# 撤销授权(删除标记,we-mp-rss 恢复拒启)
./prepare.sh revoke-we-mp-rss
```

we-mp-rss 的 compose 服务在 entrypoint 检查 `/run/authorized/.authorized`
(由 `.authorized` 只读挂载进容器);**标记缺失时容器拒绝启动并以退出码 78
退出**,即使你手动 `docker compose --profile wemp up` 也不会跑起来。

### 4. 启动 / 停止 / 查看

```bash
# ── web2rss ──
cd web2rss
docker compose --profile api build                 # 构建镜像(首次)
docker compose --profile api up -d                 # 只起 API
docker compose --profile worker up -d              # 只起 worker
docker compose --profile api --profile worker up -d  # 双进程(等价上游 start:all)
docker compose ps / logs -f / down

# ── we-mp-rss(默认:JingLu7 fork 固定版本构建)──
cd ../we-mp-rss
docker compose --profile wemp build                # 首次:从 fork 归档构建(需拉基础镜像,见下「代理」)
docker compose --profile wemp up -d                # 需先有 .authorized
docker compose ps / logs -f / down

# ── we-mp-rss(备选:上游镜像,仅 fork 构建不可行时显式启用;与 wemp 互斥)──
docker compose --profile wemp-upstream up -d
```

### 5. 静态自检(不拉镜像、不跑服务)

```bash
cd deploy/sources
./prepare.sh check
# 校验:归档 sha256、无符号链接、两个 compose 语法、.env 忽略规则
```

---

## 接口

### web2rss(容器内 :8188,默认不发布宿主端口)

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查(api up + worker 心跳年龄/存活判定) |
| GET | `/api/version` | 版本 |
| GET/POST/DELETE | `/api/subscriptions[/:id]` | 订阅增删查 |
| GET | `/api/search` | 站内搜索 |
| GET | `/api/queue` / `/api/tasks` | 队列/任务快照 |
| POST | `/api/tasks/:id/cancel` | 取消任务 |
| POST | `/api/subscriptions/:id/refresh` | 触发刷新 |
| GET | `/rss/:id` | 输出 RSS XML |
| GET | `/api/alerts` | 告警列表 |

> web2rss **无鉴权**(个人内网自用设计,见其 `src/config.ts` HOST 注释)。
> 因此**只应在可信内网暴露**;默认不发布宿主端口,需要时按 compose 注释
> 取消 `127.0.0.1:8188:8188` 映射,勿裸奔 `0.0.0.0`。

### we-mp-rss(容器内 :8001,默认不发布宿主端口)

| 路径 | 说明 |
|---|---|
| `/` | 管理界面(需登录) |
| `/api/docs` | FastAPI Swagger(无需登录,健康探针用) |
| `/api/redoc`、`/api/openapi.json` | API 文档/schema |
| `POST /api/auth/login` | 表单登录,返回 JWT(bearer) |

---

## we-mp-rss 登录步骤(授权后)

1. 浏览器打开 `http://127.0.0.1:<宿主端口>/`(需先按 compose 注释发布端口)。
2. 用 `.env` 里的 `WEMP_USERNAME` / `WEMP_PASSWORD` 登录(首次启动 init 创建的
   管理员;默认 `admin`)。
3. 进入「授权」页,**用微信扫码**完成公众号采集授权。扫码前服务只能看界面,
   **不能抓取任何公众号内容**。
4. 建议登录后立即在界面内改密;改密后同步更新 `.env` 或删卷重建。

> **不引用任何既有实例(如 164)的凭据。** 本适配的所有 secret 均由
> `prepare.sh secrets` 现场随机生成,只写入本目录 `.env`(已 gitignore)。

---

## 数据持久化

| 服务 | 卷 | 容器内路径 | 内容 |
|---|---|---|---|
| web2rss api+worker | `web2rss-data` | `/app/data` | `web2rss.db`(SQLite,WAL)+ `logs/` |
| web2rss api+worker | `web2rss-sites` | `/app/sites` | 站点抓取脚本(首启从镜像种子 104 站) |
| we-mp-rss | `wemp-data` | `/app/data` | `we_mp_rss.db`(SQLite)+ weread profile |

全部为 **compose 命名卷**,不挂载任何宿主既有目录。api 与 worker 共享同一
`web2rss-data` 卷(同一 SQLite 库),这是 web2rss 双进程架构的既定通道。

> SQLite WAL 模式下 `-wal`/`-shm` 伴生文件与主库同目录,卷内自洽;
> 备份请整卷拷,勿只拷 `.db` 主文件。

---

## 与独立 AIHOT 实例互通

两个 compose 都声明了 `aihot-net` 网络(默认 `external: false`,即各自私有)。
要与**独立部署的 AIHOT 实例**互通:

1. 确保两容器在同一 docker 网络:
   - 方式 A:两边 compose 都把 `aihot-net` 改 `external: true` + 同一 `name`;
   - 方式 B:用 `docker network connect <net> <container>` 手动接入。
2. 之后以**容器名/服务名**互访(docker 内嵌 DNS),如 AIHOT 服务名 `aihot`:
   `http://aihot:<port>`;或以宿主内网 IP + 发布端口互访。
3. web2rss 容器内要访问宿主服务(如 ollama),用 `http://172.17.0.1:<port>`
   或宿主内网 IP;**容器内 `127.0.0.1` 指容器自身**,不是宿主。

---

## 代理(GitHub/ghcr 直连不畅时,仅临时、仅公开依赖)

本目录的公开依赖下载只有两类:codeload 干净归档(prepare.sh)与 Docker 基础/
镜像拉取(base-full、上游 we-mp-rss 镜像等)。直连不畅时:

1. 先验证本机代理可用:`curl -x http://192.168.150.42:7897 -sI https://github.com`
   (有 HTTP 响应头即通;不通则换其他可用代理或换网络,勿硬试)。
2. 可用则**仅对这一条下载命令**临时注入,用完即弃:
   `https_proxy=http://192.168.150.42:7897 http_proxy=http://192.168.150.42:7897 ./prepare.sh we-mp-rss`
   Docker 拉取同理:`https_proxy=... docker compose --profile wemp build`。
3. **不改全局代理**:不写 `~/.bashrc`、不改 docker daemon 配置、不写进任何
   compose/.env 文件;实例容器内采集默认直连信源域名,不走代理。
4. 下载落点纪律:一切缓存进 `.cache/`(已 gitignore);动手前 `df -h /` 确认
   系统盘余量,大下载(基础镜像+浏览器)放 `/data` 下目录或确认根分区放得下。

## 真实限制(未经实跑验证的部分,如实列出)

1. **未构建、未运行**:本目录交付时未拉取任何大镜像、未 `docker compose up`、
   未做过任何端到端请求。`compose config` 语法通过 ≠ 镜像能构建成功 ≠ 服务能起。
2. **web2rss agent 轨依赖宿主外部组件**:订阅→抓取脚本生成/维护/全文补全/核验
   需要 ① dsh CLI(容器内无,须 `W2RSS_DSH_BIN` 指容器内可见入口)② OLLAMA_URL
   可达的模型端点。**缺这两者时 refresh(纯 TS 抓取)仍可用,agent 任务会失败**——
   这是预期行为,不是 bug。
3. **web2rss scraper 沙箱(bwrap)容器内默认不可用**:代码自行回退 tsx 直跑
   (`W2RSS_SCRAPER_SANDBOX=0` 可显式关)。勿为此镜像加特权/挂载传播。
4. **web2rss Chromium 不在镜像内**:依赖 chromium 渲染的站点脚本在容器内会
   找不到二进制(代码返回 null 并如实报错,不伪造条目)。需要渲染的站点请
   自行在镜像内加 chromium 或走 `CHROMIUM_BIN` 指外部。
   **browse-skill 与宿主浏览器可用条件是两回事**:上游开发环境里 agent 轨用
   bsk(browser-skill,真实浏览器)观察站点、宿主 chrome 供 scraper 渲染;
   容器内两者都没有——bsk 是仓库外 CLI 不在镜像内,chromium 也未装。因此
   容器部署只保证 **refresh 轨(纯 TS 抓取脚本)** 可用;agent 轨(生成/维护/
   核验)与需渲染的站点,须要么在镜像内补 chromium+bsk 依赖(未做、未验证),
   要么回到宿主环境跑。勿把「compose 能起」当成「全功能可用」。
5. **we-mp-rss 默认从 JingLu7 fork 固定版本构建**,但**未实际构建过**(本目录
   交付全程零镜像拉取零构建):fork Dockerfile 的 `FROM ghcr.io/rachelos/base-full:latest`
   是浮动 tag(非钉死 digest),构建可复现性受上游基础镜像更新影响;构建需拉
   base-full 基础镜像 + pip 清华源装依赖 + playwright 下载浏览器,耗时较长。
   fork commit `5011c08b` 与上游 tag `1.4.5` 的具体代码差异未逐行 diff(只读核对了
   Dockerfile/compose/入口/依赖清单)。备选 `--profile wemp-upstream` 用上游固定
   tag 镜像,代码非 fork 版。
6. **we-mp-rss 内置 redis server 已关**(`REDIS_SERVER_ENABLED=False`),token
   缓存走进程内;外置 Redis/MySQL/级联同步均不在本 profile 范围。
7. **资源限制为保守估值**:web2rss api 1CPU/512M、worker 2CPU/1G;we-mp-rss
   1.5CPU/1.5G。未经压测,实际占用以运行为准;内存紧张宿主请按需下调。
8. **未授权不启动**只对 we-mp-rss 生效(entrypoint 门控);web2rss 无此门控,
   因其不涉及第三方账号授权(但**无鉴权**,暴露面前需自行把关)。
9. **we-mp-rss 授权标记的 bind mount 语义**:docker 对「源不存在的 bind mount
   文件」会挂成目录;entrypoint 用 `-f` 判定故目录也拒启,但建议先
   `prepare.sh authorize-we-mp-rss` 生成真实文件再 up,避免歧义。
10. **健康探针未实跑验证**:web2rss 用 `/api/health`(源码确认存在,
    src/server.ts:400);we-mp-rss 用 `/api/docs`(FastAPI docs 默认开启,
    web.py:57 显式配置)。两者都未在真实容器里 curl 过,首启请人工确认。

---

## 纪律(本适配遵守的边界)

- 只写 `deploy/sources/`;不改其他仓/账号/宿主配置/已有服务/生产。
- 不读不写任何既有 `.env`/凭据;`prepare.sh secrets` 只新建本目录 `.env`。
- 不挂 Docker socket、不用 host 网络、不加特权、不共享旧卷;卷全为命名卷。
- 不做全局清理;不拉大镜像、不并发重任务(本目录交付全程零镜像拉取)。
- 不调模型接口、不外发、不接 Google News、不 push。
- 默认不占宿主端口;仅局域网只读前台可按注释显式发布到回环。
- 禁绝对软链:prepare.sh 全程用复制,`check` 会扫描并拒绝任何符号链接。
