# syntax=docker/dockerfile:1
#
# web2rss 容器镜像 —— 项目侧自建,钉死源码 commit dd11f9f9f68b7cd0412b46283d26f7778bf0ee02。
# 构建上下文 = prepare.sh 产出的 src/ 干净归档(见 deploy/sources/prepare.sh),
# 上游仓库本身没有任何 Dockerfile,本文件是唯一容器化定义。
#
# 真实限制(勿当万能镜像):
#   * agent 轨(订阅→抓取脚本生成/维护/全文补全/核验)依赖宿主侧两个外部组件:
#       - dsh CLI(容器内没有,须 W2RSS_DSH_BIN 指向可运行入口)
#       - OLLAMA_URL 可达的模型端点(默认 http://127.0.0.1:11434,容器内须指向宿主)
#     缺这两者时 refresh(纯 TS 抓取)仍可用,agent 任务会失败——这是预期行为。
#   * scraper 沙箱(bwrap,src/scraper-sandbox.ts)在容器内默认不可用,代码会自行
#     回退到 tsx 直跑路径(W2RSS_SCRAPER_SANDBOX=0 可显式关);勿在此镜像里加
#     特权/挂载传播去救 bwrap。
#   * Chromium 不在本镜像内(见 compose 的 browser profile 注释)。

FROM node:22.14.0-bookworm-slim AS deps
WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile --prod=false

FROM node:22.14.0-bookworm-slim AS runner
WORKDIR /app
ENV NODE_ENV=production
# curl 仅供 compose healthcheck 探测 /api/health(镜像内无其它用途)。
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*
# 容器内不跑 pnpm;tsx 由 deps 阶段带入 node_modules(运行时 start:api/start:worker 需要)。

# 源码与依赖(来自干净归档,不含 .git/凭据/运行时数据)
COPY --from=deps /app/node_modules ./node_modules
COPY package.json pnpm-lock.yaml tsconfig.json ./
COPY src ./src
COPY lib ./lib
COPY scripts ./scripts
COPY sites ./sites
COPY templates ./templates
COPY public ./public

# 运行数据落点(见 compose volumes;命名卷首次挂载会把镜像内同路径内容种入卷):
#   /app/sites            站点目录(镜像自带上游 107 站脚本,首启种子进命名卷后持久)
#   /app/data/web2rss.db  W2RSS_DB_FILE 显式指过来(默认 ROOT/web2rss.db 会被镜像层遮蔽)
#   /app/data/logs        W2RSS_LOGS_DIR
RUN mkdir -p /app/sites /app/data/logs \
    && chown -R node:node /app/sites /app/data

EXPOSE 8188
USER node
CMD ["./node_modules/.bin/tsx", "src/server.ts"]
