# domain-hub-skill

面向 Agent 的领域信息站搭建技能：用户给一句领域口味（如"具身智能"），即可独立完成
信息源发现 → 核实 → 离线转换 → Docker Compose 独立部署 → 采集 → 整理上架 →
LAN 只读发布的全闭环。**交付形态是 Docker Compose**：一个实例 = 一个独立站点
（独立 compose project、独立数据库卷、独立随机密钥），与宿主已有部署零交集。

执行入口见根 [SKILL.md](SKILL.md)（标准 skill frontmatter，面向全新 Agent）。

## 目录

```
domain-hub-skill/
├── SKILL.md                     # 技能入口：frontmatter + 全流程（领域口味 → 部署闭环）
├── README.md                    # 本文件
├── .gitignore
├── deploy/
│   ├── core/                    # 核心 A：独立 AIHOT 领域站部署（Docker Compose）
│   │   ├── README.md            #   前置事实、命令、接口与限制、验证清单
│   │   ├── new-instance.sh      #   新建实例（web 只绑回环 + LAN 只读网关）
│   │   ├── up.sh                #   启动/停止（重跑不清库）
│   │   ├── build-image.sh       #   可选：从干净固定版本重建镜像
│   │   └── gateway.conf.template#   LAN 只读网关 nginx 配置模板
│   └── sources/                 # 可选 B：web2rss / we-mp-rss 适配（默认不启用）
│       ├── README.md            #   固定版本、命令、接口、真实限制
│       ├── prepare.sh           #   下载/校验/配置/授权门控（不启动服务）
│       ├── web2rss/             #   通用网页→RSS（无原生 RSS 的站点按需路由）
│       └── we-mp-rss/           #   微信公众号 RSS（人工扫码授权门控）
├── scripts/                     # 实例运营脚本（采集/整理/查看/验证）
│   ├── collect-now.sh           #   唯一采集入口（只访公开 RSS，零模型外呼）
│   ├── list-unread.sh           #   列出已采集未公开的真实文章（只读）
│   ├── curate.sh                #   整理上架（官方发布管线，不造假评分）
│   ├── human-curate.mjs         #   curate.sh 在容器内执行的整理脚本
│   └── verify-site.sh           #   公共面验证 + LAN 网关隔离检查
└── skills/
    └── aihot-migrate/           # 迁移子技能：源→站点的确定性离线转换
        ├── SKILL.md
        ├── references/input-contract.md
        ├── scripts/convert.py / check_consistency.py
        ├── tests/               #   79 例离线回归
        └── examples/            #   合成可复跑样例（纯虚构）
```

## 快速开始（最少命令）

```bash
# 0) 离线回归与合成样例（不触网，先确认环境）
python3 -B -m unittest discover -s skills/aihot-migrate/tests
python3 skills/aihot-migrate/scripts/convert.py \
    skills/aihot-migrate/examples/report.demo.json \
    skills/aihot-migrate/examples/verified.demo.json --out /tmp/demo-out

# 1) 信息源发现：调用通用 domain-scout-skill（GitHub JingLu7/domain-scout-skill 固定 commit
#    干净归档，或宿主已安装副本；缺位时按 SKILL.md 手工通道）
#    产出 report.json；再按 input-contract.md 准备同批 verified.json。

# 2) 离线转换（不联网）
python3 skills/aihot-migrate/scripts/convert.py report.json verified.json --out out-mysite
#    → out-mysite/sources.json（仅当有合格源）+ audit.json

# 3) 部署（Docker Compose 独立实例；web 只绑 127.0.0.1，LAN 只读网关另绑 LAN 地址）
deploy/core/new-instance.sh --name mysite --domain-config mysite.site.json \
    --sources out-mysite/sources.json --port 3210
deploy/core/up.sh --name mysite

# 4) 采集 → 整理 → 上架 → 验证
scripts/collect-now.sh --name mysite
scripts/list-unread.sh --name mysite --limit 50
#    执行 Agent 依据真实原文编辑 curated.json（不捏造评分），然后：
scripts/curate.sh --name mysite --curation curated.json
scripts/verify-site.sh --name mysite

# 停止（数据卷保留）
deploy/core/up.sh --name mysite --down
```

## 关键设计

- **模型默认全关**：`MODEL_CALLS_ENABLED=false`，分析任务零外呼零费用；公开上架的正路是
  整理（`curate.sh`，走官方发布管线，写 `analyses(origin='rule')` + `editorial_overrides`
  + 审计），或以后显式打开模型（本部署默认不做）。
- **LAN 只读发布**：管理后台与写 API 只绑宿主回环；LAN 地址只走 nginx 只读网关
  （仅局域网段、仅 GET/HEAD、仅前台与只读接口；`/admin*`、`/api/admin|auth|ingest*` 403，
  非 GET/HEAD 405）。`verify-site.sh` 实测这些隔离。
- **无原生 RSS 的站点**：按需路由 `deploy/sources/` 的 web2rss（通用网页→RSS）或
  we-mp-rss（微信公众号，人工扫码授权门控；we-mp-rss 默认从 JingLu7 fork 固定
  版本构建，上游镜像仅备选）；两者默认不启用、不占宿主端口。
  **Google News 仅可达且明确授权代理时才允许**，默认不接。
- **证据纪律**：公开面每条都是真实采集文章；整理只编辑标题/摘要/理由；
  无模型不捏造评分（score 保持 NULL，也不得"生成"评分）；执行 Agent 的编辑如实记为
  "执行方编辑"（审计标记记录实际执行者），不标成模型分析、也不另造"AI 生成"标记。

## 限制（如实）

- 交付时未启动真实站点：compose 语法、镜像入口、离线回归、网关隔离行为（mock 上游实测）
  已验证；真实采集/上架/验证全链路属上线待做（清单见 `deploy/core/README.md`）。
- `convert.py` 只处理 rss 源离线预览；站名/行业词真正替换需改 `site/site.ts` 重建镜像。
- 兼容性以目标仓库实际代码为准；未在真实目标站点上执行过端到端迁移。

## 上游与关联仓库（均为独立仓库，本仓库不绑定其分支）

- 信息源发现：[JingLu7/domain-scout-skill](https://github.com/JingLu7/domain-scout-skill)
- 抓取适配：[JingLu7/web2rss](https://github.com/JingLu7/web2rss)、[JingLu7/we-mp-rss](https://github.com/JingLu7/we-mp-rss)
- 下游目标：[JingLu7/AIHOT](https://github.com/JingLu7/AIHOT)