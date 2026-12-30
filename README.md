# domain-hub-skill

面向 Agent 的领域信息平台：自动发现、抓取、聚合领域信息源，并持续构建与维护领域知识库。

## 项目目标

为 Agent 提供可复用的领域信息能力：上游候选技能负责发现与接入信息源，下游技能负责内容聚合与知识库构建。本仓库以子 Skill 形式承载各环节，逐步拼装成完整的领域信息平台。

## 当前状态

当前仓库仅包含一个迁移子 Skill 旧稿（aihot-migrate），整体开发目标待定，尚未验证兼容性，不绑定具体板块或分支。

## 目录

```
domain-hub-skill/
├── README.md
├── .gitignore
└── skills/
    └── aihot-migrate/        # AIHOT 迁移子 Skill 旧稿（待开发）
        ├── SKILL.md
        ├── scripts/convert.py
        └── tests/test_convert.py
```

## 离线测试命令

在 `skills/aihot-migrate/` 目录下执行（不触网）：

```bash
cd skills/aihot-migrate
python3 -B -m unittest discover -s tests
```

## 数据流

```
信息源发现 → 内容抓取/订阅接入 → 内容聚合转换 → 知识库构建
```

上游候选与入口（均为独立仓库，本仓库不绑定其板块/分支，兼容性未验证）：

- 上游候选（信息源发现）：[JingLu7/domain-scout-skill](https://github.com/JingLu7/domain-scout-skill)
- 抓取入口：[JingLu7/web2rss](https://github.com/JingLu7/web2rss)、[JingLu7/we-mp-rss](https://github.com/JingLu7/we-mp-rss)、原生 RSS / Google News
- 下游目标（知识库构建）：[JingLu7/AIHOT](https://github.com/JingLu7/AIHOT)
