# domain-hub-skill

告诉 Agent 你关注的领域、想看什么、想排除什么。它会寻找并核实信源，按你的偏好调整 AIHOT 的筛选规则和主题，使用 Docker 搭建独立的信息站。

## 快速开始

安装后，直接对 Agent 说：

> 用 domain-hub-skill 帮我搭一个机器人资讯站，叫「机器人前沿」。我想看具身智能、开源项目、论文和工程实践，尤其关注有代码或实测数据的内容。排除招聘和融资消息。部署到我的服务器，完成后把访问地址发给我。

只有领域名也可以。比如「帮我建一个空调资讯站」。如果家用选购和工业制冷会导向不同的信源，Agent 会先确认你的关注范围。已有常读的网站或公众号，可以一起告诉它。

**你无需手动运行部署命令或准备配置文件。** Agent 会检查环境，遇到部署授权、账号扫码或模型接入等需要你参与的步骤时再说明。

## 安装

1. 下载 [hub/mvp 分支 ZIP](https://github.com/JingLu7/domain-hub-skill/archive/refs/heads/hub/mvp.zip) 并解压。保留整个目录，脚本和部署模板也在里面。
2. 如果 Agent 支持从本地目录加载 Skill，选择包含根级 `SKILL.md` 的目录。也可以直接用能读写文件和执行命令的 Agent 打开该目录，告诉它「请先阅读根目录的 SKILL.md」，再给出上面的建站需求。
3. 让 Agent 能访问目标部署环境。部署需要 Docker Compose、Bash、Python 3 和可访问的信源。Agent 会核对 AIHOT 源码、构建依赖和可用端口。

## 建好后能看到什么

- **精选和全部动态**。首次展示目标为 20 篇，两个列表合计至少 10 篇不同的真实文章。精选可以更少，数量不足会说明原因。
- **领域主题**。例如机器人站可按 ROS、运动控制、具身智能浏览，点进主题查看匹配的文章。
- **交付说明**。Agent 返回访问地址、已接入的信源、可读文章数量，以及自动更新和模型评分的实际启用情况。

## 模型与访问权限

站点默认关闭自动模型调用。首批文章可由 Agent 根据原文整理。需要自动分析时，告诉 Agent 你授权使用的模型服务，例如本地 Ollama。密钥通过部署环境提供，请勿粘贴到对话或提交到仓库。

每个站点使用独立的 Docker Compose 项目和数据卷。局域网访问只开放只读页面和接口，管理功能保留在部署主机。公众号接入需要本人授权。

## 工作方式

| 环节 | 由 Agent 调用的工具 |
| --- | --- |
| 发现信源 | [domain-scout-skill](https://github.com/JingLu7/domain-scout-skill) 或你提供的来源 |
| 建立订阅 | 优先使用原生 RSS，按需使用 [web2rss](https://github.com/JingLu7/web2rss) 和 [we-mp-rss](https://github.com/JingLu7/we-mp-rss) |
| 迁移与部署 | [迁移 Skill](skills/aihot-migrate/SKILL.md) 转换已核实的订阅，Agent 按偏好修改 [AIHOT](https://github.com/JingLu7/AIHOT) 并部署 |

**当前进展**　机器人示例站经现场调整后展示了 17 篇文章。新版 Skill 尚未独立从零复验，示例结果不能保证其他领域的覆盖率或持续更新效果。

## 开发者参考

[Agent 执行指南](SKILL.md) · [Docker 部署](deploy/core/README.md) · [可选信源服务](deploy/sources/README.md) · [转换输入说明](skills/aihot-migrate/references/input-contract.md)
