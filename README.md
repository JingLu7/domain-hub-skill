# domain-hub-skill

面向 Agent 的领域信息平台：自动发现、抓取、聚合领域信息源，并持续构建与维护领域知识库。本仓库以子 Skill 形式承载各环节，逐步拼装成完整的领域信息平台。

## 当前状态

含一个迁移子 Skill（aihot-migrate）：把已核实的领域信息源确定性地转换为信息聚合站点（AIHOT 系）可导入的离线产物。契约通用——不内置行业标签、板块或站点；标签词表、分档枚举、实体一律取自目标项目现场快照（由执行 Agent 读取写入输入）。兼容性以目标仓库实际代码为准，尚未在真实目标上执行过迁移。

## 目录

```
domain-hub-skill/
├── README.md
├── .gitignore
└── skills/
    └── aihot-migrate/
        ├── SKILL.md                  # 迁移执行流程（证据/范围/核查/验收）
        ├── references/
        │   └── input-contract.md     # 输入契约与目标快照读取方法
        ├── scripts/convert.py        # 确定性离线转换（仅标准库，不联网）
        ├── scripts/check_consistency.py # 离线一致性核验（预期 vs 实际全量回读）
        ├── tests/test_convert.py     # 离线回归（79 例，正反例覆盖）
        └── examples/                 # 合成可复跑样例（纯虚构，无真实数据）
            ├── report.demo.json
            └── verified.demo.json
```

## 用法

### 离线回归与样例复跑（不触网）

```bash
cd skills/aihot-migrate
python3 -B -m unittest discover -s tests          # 79 tests OK
python3 scripts/convert.py examples/report.demo.json \
    examples/verified.demo.json --out /tmp/demo-out   # 重跑产物逐字节一致
```

### 真实迁移（需目标仓库与用户授权）

1. 执行 Agent 读目标仓库现场，按 `references/input-contract.md` 第 4 节生成 `target_snapshot`（信源配置哈希、标签词表、分档枚举、已核实体、存量源）。
2. 核实方（Agent 或人工）准备 `report.json`（候选，Scout 报告或人工报告均可）与 `verified.json`（同批证据：run_id/domain 一致、范围/禁查/写入授权表态、逐源结构化证据；每条须含 selected/freshness 证据，见 input-contract.md 第 4a 节）。
3. 运行 `scripts/convert.py` 产出 `sources.json`（仅当有合格源）+ `audit.json`（输入/目标双摘要、逐项去向、存量核对）。
4. 写入、投递、启用调度均需用户明确授权；无授权只预览。写入前重验快照哈希，写入后回读核对并留恢复路径。

### 新站/空库导入与一致性核验（可执行交付核对）

新站只有空库时，**先把样例换成真实源再 seed，禁止先 seed 旧样例**；不得触碰存量。导入后做整库全量回读对比：

```bash
cd skills/aihot-migrate
# EXPECTED=预期信源集合 {sources:[...]}；ACTUAL=目标库全量回读（seed 后导出）
python3 scripts/check_consistency.py EXPECTED.json ACTUAL.json
# 退出码 0=完全一致；1=有差异（逐条打印 MISSING/EXTRA/DIFF）；2=输入错误
```

核验维度：ID 集合（缺失/多余）、受管字段（enabled/tier/name 等，两边都给出才比，缺失不猜相等）、paused 行不判差异。恢复演练后重跑本脚本，EXPECTED 应等于恢复前快照（终态一致）。

## 限制

- convert.py 只处理 rss 源的离线预览产物；web_list/json_list/公众号等 kind 不在当前范围。
- 脚本不联网、不读凭据、不推断分档、不内置词表；证据缺失一律待验，不伪造。
- 程序只做形式校验（格式/枚举/范围/哈希形态），不判断证据真伪；"已核实"由核实方负责（见 references/input-contract.md 第 5 节）。
- 目标放行需条目携带 target_contract 已核标志与依据（目标版本/读取器路径/实核摘要），且契约 id 在支持白名单内；缺证/未知/不支持只预览。
- 未在任何真实目标站点上执行过端到端迁移；目标侧行为（seed 幂等、字段白名单、阈值校准）以目标仓库实际代码为准。

## 数据流

```
信息源发现（Scout 或人工准备） → 同批核实证据 → 离线转换/审计 → 授权后导入目标站点 → 知识库构建
```

上游候选与入口（均为独立仓库，本仓库不绑定其板块/分支，兼容性未验证）：

- 上游候选（信息源发现）：[JingLu7/domain-scout-skill](https://github.com/JingLu7/domain-scout-skill)
- 抓取入口：[JingLu7/web2rss](https://github.com/JingLu7/web2rss)、[JingLu7/we-mp-rss](https://github.com/JingLu7/we-mp-rss)、原生 RSS / Google News
- 下游目标（知识库构建）：[JingLu7/AIHOT](https://github.com/JingLu7/AIHOT)