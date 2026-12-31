---
name: domain-hub-skill
description: 领域信息站搭建与迁移：给一句领域口味或一份已核实信息源列表，Agent 读用户原话与目标仓库现场源码直接迁移改造，Docker Compose 独立部署交付，浏览器逐项核对品牌/侧栏/分类/主题文章。当用户要求"搭一个 XX 领域的信息站/日报站"、"把信息源部署成网站"、"迁移/改造信息聚合站点（如 AIHOT 系）"时使用。
---

# domain-hub-skill — 领域信息站搭建与迁移

主线一句话：**Agent 读用户的原话和目标项目的现场源码，直接动手迁移**。改哪里见下方清单，一切以目标仓库当前版本的实际代码为准，按目标版本调整，不猜、不发明流程。沿用仓库里已有的确定性 RSS 转换脚本（`skills/aihot-migrate/scripts/convert.py`）和 Docker 部署工具（`deploy/core/`、`scripts/`），不新设 JSON 契约、证据文件、强制校验程序。

## 从用户的一句话开始

你负责执行完整流程。用户只需说明关注领域，可补充偏好、排除项或已有信源。直接使用已有信息，不要求用户复制技术提示词、填写 JSON 或手动执行下面的命令。

1. **确认范围**。保留用户原话。只有歧义会改变信源选择时才追问，允许选择全部。区分不展示与禁止调研，后者也约束上游工具。仅在缺少必要授权或环境信息时请用户补充。
2. **检查环境**。确认目标 AIHOT 源码和版本、部署权限、Docker Compose、构建依赖、端口与隔离目录。按 [部署说明](deploy/core/README.md) 准备，不覆盖已有站点。
3. **建立订阅**。有来源就核实，缺少时用 [domain-scout-skill](https://github.com/JingLu7/domain-scout-skill) 或直接调研公开来源。无原生 RSS 时按[信源接入说明](deploy/sources/README.md)选用 web2rss 或 we-mp-rss，扫码由用户完成。Google News 仅在获准代理可用时接入。按[输入说明](skills/aihot-migrate/references/input-contract.md)自行整理同批报告和核实结果。暂无可用来源时继续调研和准备，不导入空包。
4. **迁移并部署**。按下表和[迁移 Skill](skills/aihot-migrate/SKILL.md)核对目标源码，结合偏好和来源证据分档。使用修改后的源码重建镜像并更新前端资源版本。检查浏览器加载脚本后的实际品牌，避免缓存恢复旧站名。
5. **交付**。按下文核对真实内容。返回访问地址、有效来源、去重可读篇数、自动更新和模型调用的实际状态及缺口。默认模型关闭时由执行 Agent 按原文整理，注明实际编辑方式，保留空评分。未授权不启用模型或外发。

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

## Agent 执行参考（在仓库根目录运行，先替换占位符）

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

# 6) 验证 + 由 Agent 在浏览器核对交付项
scripts/verify-site.sh --name <名>
```

## 模型环境

LLM_BASE_URL / LLM_MODEL / LLM_API_KEY 由用户注入实例 `.env`，文档与仓库不写真实地址与密钥。项目内已授权环境可使用 239 的 Ollama（qwen4-35b-a3b:latest），其他环境按用户提供的配置执行。注意：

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
