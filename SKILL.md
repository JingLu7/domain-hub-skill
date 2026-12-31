---
name: domain-hub-skill
description: 领域信息站搭建与迁移：给一句领域口味或一份已核实信息源列表，Agent 读用户原话与目标仓库现场源码直接迁移改造，Docker Compose 独立部署交付，浏览器逐项核对品牌/侧栏/分类/主题文章。当用户要求"搭一个 XX 领域的信息站/日报站"、"把信息源部署成网站"、"迁移/改造信息聚合站点（如 AIHOT 系）"时使用。
---

# domain-hub-skill — 领域信息站搭建与迁移

主线一句话：**Agent 读用户的原话和目标项目的现场源码，直接动手迁移**。改哪里见下方清单，一切以目标仓库当前版本的实际代码为准，按目标版本调整，不猜、不发明流程。沿用仓库里已有的确定性 RSS 转换脚本（`skills/aihot-migrate/scripts/convert.py`）和 Docker 部署工具（`deploy/core/`、`scripts/`），不新设 JSON 契约、证据文件、强制校验程序。

## 迁移提示词（可直接粘贴给执行 Agent）

> 把 <目标仓库路径> 迁移成 <站名> 领域信息站。要求：
>
> 1. 先读目标仓库现场源码和我给的信息源列表，再动手；一切以目标仓库当前版本实际代码为准，照下面的文件清单改，不要凭空发挥。
> 2. 品牌与侧栏：`site/site.ts` 换成新站名/领域文案；侧栏主体名单、别名与分类在 `industry/taxonomy.ts` 调整。品牌署名不是旧域残留，别误删。
> 3. 主题：重写 `industry/topics.json`，并用真实采集条目核对与实际主题匹配，不做纯关键词替换。
> 4. 信息源：上游工具核实过的 RSS 用 `skills/aihot-migrate/scripts/convert.py` 离线转成 sources.json；分档按我的口味与主体证据，不凭平台名义抬档。
> 5. 筛选：`industry/prompts/` 的预筛/评分/摘要提示词按我的口味改写，写清重要与噪声的正反例；`industry/selection.ts` 门槛沿用，按真实样本校准，不凑数。
> 6. 个人条款、隐私、上线出刊时间默认不动；全文展示默认关。
> 7. 模型环境我在 .env 注入 LLM_BASE_URL / LLM_MODEL / LLM_API_KEY（当前默认是局域网 .239 的 Ollama，模型 qwen4-35b-a3b:latest）；注意 compose 相关开关与容器到模型服务的可达性；没有我的额外授权不换模型、不跑批。
> 8. Docker 独立部署必须用改后的源码重建镜像（deploy/core/build-image.sh）并使用新版本资源，不能只改 title 或复用旧镜像默认文案。
> 9. 交付验收用浏览器看：左上品牌、侧栏、分类正确，每个主题点进去有对应真实文章；首次真实公开可读、去重后至少 10 篇，目标 20 篇，精选可少，缺口据实说。
> 10. 禁止模拟成功：采不到、跑不通就如实报告缺口，不编数据、不捏造评分、不把"配置已写入"说成"已运行"。

## 迁移要改什么（照目标仓库实际代码核对后动手）

| 改什么 | 参考文件 | 要点 |
|---|---|---|
| 站名/品牌/侧栏 | `site/site.ts` | 站名、标语、侧栏文案；品牌署名（产品名/署名文本）不是旧域残留，不按关键词误删 |
| 主体名单/别名/分类 | `industry/taxonomy.ts` | 主体、别名与分类按用户口味重写；词表零内置，只认目标现场 |
| 主题 | `industry/topics.json` | 重写主题清单，用真实采集条目核对匹配；语义规则不做纯关键词替换 |
| 信息源 | `industry/sources.json` | 上游核实的 RSS 经 convert.py 离线转换产出；分档按用户口味与主体证据 |
| 预筛/评分/摘要 | `industry/prompts/`（prefilter、selection-score、story-digest 等） | 按用户口味改写，带重要/噪声正反例与边界 |
| 入选门槛 | `industry/selection.ts` | 沿用现有门槛，按真实样本校准；不凑数、不照搬旧行业阈值 |
| 默认不动 | 个人条款、隐私、上线出刊时间、时区 | 逐项核对但不改；全文展示默认关；禁止新增权限、费用、外发 |

信息源上游：上游工具（如 domain-scout）核实的 RSS，或用户直接给的源列表；核实 = 实抓首样 + 可达性 + 时间，未实测不标"已核实"。

## 操作说明（命令在仓库根执行）

```bash
# 1) 离线转换（不联网）：report + verified → sources.json（仅当有合格源）
python3 skills/aihot-migrate/scripts/convert.py <report.json> <verified.json> --out <新目录>

# 2) 改目标仓库源码后，从改后源码重建镜像（必须；不能只改 title）
deploy/core/build-image.sh

# 3) 新建实例并启动（web 只绑 127.0.0.1，LAN 只读网关另绑）
deploy/core/new-instance.sh --name <名> --domain-config <站>.site.json \
  --sources <转换产物>/sources.json --port <端口>
deploy/core/up.sh --name <名>

# 4) 采集（唯一采集入口，只访公开 RSS）
scripts/collect-now.sh --name <名>

# 5) 整理上架：看真实文章 → 按原文编辑 → 走官方发布管线
scripts/list-unread.sh --name <名> --limit 50
scripts/curate.sh --name <名> --curation curated.json

# 6) 验证 + 浏览器人工核对交付项
scripts/verify-site.sh --name <名>
```

## 模型环境

LLM_BASE_URL / LLM_MODEL / LLM_API_KEY 由用户注入实例 `.env`，文档与仓库不写真实地址与密钥。当前默认环境：局域网 .239 机器的 Ollama，模型 qwen4-35b-a3b:latest。注意：

- 核对 compose 里模型相关开关与实际调用路径；模型未启用时公开面不依赖模型也能运行。
- 容器要能到达模型服务：容器内的回环地址不是宿主，按 compose 网络配置核对可达性后再启用。
- 没有用户额外授权，不换模型、不做模型试验、不跑批。

## 交付验收（浏览器逐项看，禁止模拟成功）

- 左上品牌、侧栏主体/分类显示为新站内容；
- 每个主题点进去有对应真实文章；
- 首次真实公开可读、去重后至少 10 篇，目标 20 篇；精选可少，但缺口据实说；
- 采不到就报缺口：不编造、不捏造评分、不把"配置已写入"冒充"已运行"。

## 纪律

- 可机械判断的同类错误多次复现，才考虑新增脚本；语义问题用正反例与边界说明，不写校验器。
- 隔离：不动宿主上其他部署与凭据，实例密钥只存实例目录（0600，不入库）；LAN 只读网关纪律照 `deploy/core/README.md`。
- 不展开开发：迁移即迁移，不加新功能；证据不足即停并报告缺口。