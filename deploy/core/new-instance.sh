#!/usr/bin/env bash
# hub/mvp core A: create one standalone AIHOT domain-site instance directory.
#
# Writes ONLY inside the instance directory and the generated deploy tree.
# Never touches the running AIHOT deployment, other repos, host config or .env files.
# Secrets are generated fresh per instance and stored 0600 inside the instance dir.
set -euo pipefail

usage() {
  cat <<'EOF'
用法: deploy/core/new-instance.sh --name NAME --domain-config FILE [--sources FILE] [--port PORT]
      [--lan-addr ADDR] [--no-lan-gateway] [--force]

  --name           实例名，必须匹配 ^[a-z][a-z0-9-]{2,30}$（用作 compose project、容器前缀、目录名）
  --domain-config  站点领域配置 JSON（见 deploy/core/README.md 的格式）
  --sources        转换后的 sources.json（AIHOT industry/sources.json 同格式）；不给则用空信源表
  --port           本机网页端口，默认 3210（必须空闲；绑定 127.0.0.1，仅本机可访问）
  --lan-addr       LAN 只读网关绑定地址（默认自动探测本机 en* 网卡 IPv4）；
                   网关仅暴露 GET/HEAD 前台，管理后台与写 API 一律不进 LAN（见 README「LAN 只读发布」）
  --no-lan-gateway 不生成 LAN 只读网关（仅本机回环访问）
  --force          允许覆盖已存在的实例目录（先自行确认目录里没有重要数据）

实例目录: <repo>/instances/<name>/
  compose.yml      生成的 compose（无 build、无 container_name、唯一 project/network/volume）
  env              实例环境变量（0600，含随机 secret，勿提交、勿外传）
  sources.json     使用的信源表副本
  site.json        领域配置副本
  gateway.conf     LAN 只读网关配置（仅 --lan-addr 或自动探测成功时生成）
EOF
}

NAME="" DOMAIN_CONFIG="" SOURCES="" PORT="3210" FORCE=0 LAN_ADDR="" NO_LAN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME="${2:?}"; shift 2 ;;
    --domain-config) DOMAIN_CONFIG="${2:?}"; shift 2 ;;
    --sources) SOURCES="${2:?}"; shift 2 ;;
    --port) PORT="${2:?}"; shift 2 ;;
    --lan-addr) LAN_ADDR="${2:?}"; shift 2 ;;
    --no-lan-gateway) NO_LAN=1; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

[ -n "$NAME" ] && [ -n "$DOMAIN_CONFIG" ] || { usage; exit 2; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
INSTANCE_DIR="$REPO_ROOT/instances/$NAME"

# --- 名称与端口检查 -----------------------------------------------------------
if ! printf '%s' "$NAME" | grep -Eq '^[a-z][a-z0-9-]{2,30}$'; then
  echo "实例名不合法: $NAME（须匹配 ^[a-z][a-z0-9-]{2,30}$）" >&2; exit 2
fi
if ! printf '%s' "$PORT" | grep -Eq '^[0-9]{2,5}$'; then
  echo "端口不合法: $PORT" >&2; exit 2
fi
if [ ! -f "$DOMAIN_CONFIG" ]; then echo "找不到领域配置: $DOMAIN_CONFIG" >&2; exit 2; fi
if [ -n "$SOURCES" ] && [ ! -f "$SOURCES" ]; then echo "找不到 sources 文件: $SOURCES" >&2; exit 2; fi

# LAN 网关地址：未指定时自动探测本机非回环 IPv4（第一块 en* 网卡）；探测不到则不生成网关。
if [ "$NO_LAN" != "1" ] && [ -z "$LAN_ADDR" ]; then
  LAN_ADDR="$(ip -4 -o addr show scope global 2>/dev/null | awk '$2 ~ /^en/ {print $4; exit}' | cut -d/ -f1)"
  [ -n "$LAN_ADDR" ] || LAN_ADDR="$(ip -4 -o addr show scope global 2>/dev/null | awk '$2 != "lo" {print $4; exit}' | cut -d/ -f1)"
fi
if [ -n "$LAN_ADDR" ] && ! printf '%s' "$LAN_ADDR" | grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}$'; then
  echo "LAN 地址不合法: $LAN_ADDR（须为 IPv4，如 192.168.1.10）" >&2; exit 2
fi
LAN_PORT=""
if [ -n "$LAN_ADDR" ]; then
  LAN_PORT=$(( PORT + 1000 ))
  if [ "$LAN_PORT" -gt 65535 ]; then
    echo "LAN 网关端口 $LAN_PORT 超出范围（--port 太大）" >&2; exit 2
  fi
fi

if [ -e "$INSTANCE_DIR" ]; then
  if [ "$FORCE" != "1" ]; then
    echo "实例目录已存在: $INSTANCE_DIR（确认后可加 --force 重建生成物；数据库卷不会被动）" >&2; exit 3
  fi
  # 只允许重建生成物，绝不删除卷或数据目录
  find "$INSTANCE_DIR" -maxdepth 1 -name 'compose.yml' -o -maxdepth 1 -name 'env' -o -maxdepth 1 -name 'site.json' -o -maxdepth 1 -name 'sources.json' | while read -r f; do rm -f "$f"; done
fi

command -v docker >/dev/null || { echo "需要 docker" >&2; exit 1; }
command -v python3 >/dev/null || { echo "需要 python3（校验 JSON 与生成配置）" >&2; exit 1; }

# 端口空闲检查（0.0.0.0 与 :: 都查；web 绑回环、LAN 网关另查 LAN_PORT）
PORTS_TO_CHECK="$PORT"
[ -n "$LAN_PORT" ] && PORTS_TO_CHECK="$PORT $LAN_PORT"
for p in $PORTS_TO_CHECK; do
  if ss -tln 2>/dev/null | grep -Eq "[:.]$p([[:space:]]|$)"; then
    echo "端口 $p 已被占用" >&2; exit 4
  fi
  if command -v docker >/dev/null && docker ps --format '{{.Ports}}' 2>/dev/null | grep -Eq "[:.]$p->"; then
    echo "端口 $p 已被某个容器映射" >&2; exit 4
  fi
done

# compose project 唯一性：不允许与现有 project 重名
EXISTING_PROJECTS="$(docker ps -a --format '{{.Label "com.docker.compose.project"}}' 2>/dev/null | sort -u | grep -v '^$' || true)"
if printf '%s\n' "$EXISTING_PROJECTS" | grep -Fxq "$NAME"; then
  echo "已有容器使用 compose project '$NAME'，换一个实例名" >&2; exit 5
fi
if docker network ls --format '{{.Name}}' 2>/dev/null | grep -Eq "^${NAME}(_|-)"; then
  echo "已存在以 '$NAME' 开头的 network" >&2; exit 5
fi
if docker volume ls --format '{{.Name}}' 2>/dev/null | grep -Eq "^${NAME}(_|-)"; then
  echo "已存在以 '$NAME' 开头的 volume" >&2; exit 5
fi

mkdir -p "$INSTANCE_DIR"
chmod 700 "$INSTANCE_DIR"

# --- 领域配置校验与拷贝 -------------------------------------------------------
python3 - "$DOMAIN_CONFIG" "$INSTANCE_DIR/site.json" <<'PY'
import json, re, sys
src, dst = sys.argv[1], sys.argv[2]
cfg = json.load(open(src, encoding="utf-8"))
errs = []
name = cfg.get("name")
if not isinstance(name, str) or not name.strip():
    errs.append("name 必填（站名）")
subject = cfg.get("subject")
if not isinstance(subject, str) or not subject.strip():
    errs.append("subject 必填（行业词，如 '法律'、'黄金'）")
if errs:
    print("领域配置校验失败: " + "; ".join(errs), file=sys.stderr); sys.exit(2)
json.dump(cfg, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY

# --- sources.json 校验（AIHOT industry/sources.json 同格式） ------------------
if [ -n "$SOURCES" ]; then
  cp "$SOURCES" "$INSTANCE_DIR/sources.json"
else
  printf '{\n  "sources": []\n}\n' > "$INSTANCE_DIR/sources.json"
fi
python3 - "$INSTANCE_DIR/sources.json" <<'PY'
import json, re, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
sources = data.get("sources")
if not isinstance(sources, list):
    print("sources.json 缺少数组字段 sources", file=sys.stderr); sys.exit(2)
id_re = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")
kinds = {"rss", "web_list", "json_list", "x_search", "mp_account", "external"}
seen = set()
for i, s in enumerate(sources):
    sid = s.get("id", "")
    if not isinstance(sid, str) or not id_re.match(sid):
        print(f"sources[{i}].id 不合法: {sid!r}", file=sys.stderr); sys.exit(2)
    if sid in seen:
        print(f"sources[{i}] id 重复: {sid}", file=sys.stderr); sys.exit(2)
    seen.add(sid)
    if s.get("kind") not in kinds:
        print(f"sources[{i}].kind 不合法: {s.get('kind')!r}", file=sys.stderr); sys.exit(2)
    cfg = s.get("config")
    if not isinstance(cfg, dict):
        print(f"sources[{i}].config 必须是对象", file=sys.stderr); sys.exit(2)
    mode = s.get("participation_mode", "editorial")
    if mode not in ("editorial", "hot_signal", "isolated"):
        print(f"sources[{i}].participation_mode 不合法: {mode!r}", file=sys.stderr); sys.exit(2)
print(f"sources.json 校验通过: {len(sources)} 个信源")
PY

# --- 生成随机 secret（仅存实例目录，0600） ------------------------------------
rand_hex() { od -An -N"$1" -tx1 /dev/random | tr -d ' \n'; }
SESSION_SECRET="$(rand_hex 32)"
IMG_PROXY_SIGN_SECRET="$(rand_hex 32)"
POSTGRES_PASSWORD="$(rand_hex 18)"
INGEST_TOKEN="$(rand_hex 24)"
ADMIN_PASSWORD="$(rand_hex 12)"   # base64-ish 24 hex chars ≥ 12

ENV_FILE="$INSTANCE_DIR/env"
umask 077
cat > "$ENV_FILE" <<EOF
# 实例 $NAME 的环境变量（本脚本生成；0600；勿提交、勿复制到其他实例）
# compose 里通过 env_file 注入；DATABASE_URL 等由 compose.yml 用这些值拼出。
SITE_URL=http://localhost:$PORT
ADMIN_PASSWORD=$ADMIN_PASSWORD
SESSION_SECRET=$SESSION_SECRET
IMG_PROXY_SIGN_SECRET=$IMG_PROXY_SIGN_SECRET
POSTGRES_PASSWORD=$POSTGRES_PASSWORD
INGEST_TOKEN=$INGEST_TOKEN
INGEST_RATE_LIMIT=10
# 全部外发与模型默认关闭：采集只由人显式触发，模型调用一律禁用。
COLLECT_ENABLED=false
MODEL_CALLS_ENABLED=false
FEISHU_CONTENT_PUSH_ENABLED=false
FEISHU_INTERNAL_ENABLED=false
DINGTALK_CONTENT_PUSH_ENABLED=false
INDEXNOW_SUBMIT_ENABLED=false
BAIDU_PUSH_ENABLED=false
TRUST_PROXY=false
ALLOW_PRIVATE_NETWORK_FETCH=false
AIHOT_RELEASE=hub-mvp-$NAME
EOF
chmod 600 "$ENV_FILE"

# --- 生成 compose.yml ---------------------------------------------------------
# 与上游 a040b22 docker-compose.yml 同构，但：
#  - 无 build（用本机已缓存的 aihot-app:latest，只读复用，不复用其容器/卷/密钥）
#  - 无 container_name；project/network/volume 全部带实例名前缀，唯一
#  - 不挂载宿主任意路径；只有命名卷
#  - 资源限制最小化；db 不对外发布端口
#  - web 端口可配；api 仅内部网络
umask 022
cat > "$INSTANCE_DIR/compose.yml" <<EOF
# 由 deploy/core/new-instance.sh 生成 —— 实例 $NAME。重跑脚本可再生成，数据库卷不受影响。
name: $NAME

x-app: &app
  image: ${AIHOT_IMAGE:-aihot-app:latest}
  restart: unless-stopped

x-backend: &backend
  <<: *app
  env_file: env
  environment: &backend-env
    NODE_ENV: production
    DATABASE_URL: postgres://aihot:\${POSTGRES_PASSWORD}@db:5432/aihot
    AIHOT_DATA_DIR: /data
    API_BASE_URL: http://api:3001
    INGEST_RATE_LIMIT: \${INGEST_RATE_LIMIT:-10}
    COLLECT_ENABLED: "false"
    MODEL_CALLS_ENABLED: "false"
    FEISHU_CONTENT_PUSH_ENABLED: "false"
    FEISHU_INTERNAL_ENABLED: "false"
    DINGTALK_CONTENT_PUSH_ENABLED: "false"
    INDEXNOW_SUBMIT_ENABLED: "false"
    BAIDU_PUSH_ENABLED: "false"
    ALLOW_PRIVATE_NETWORK_FETCH: "false"
  volumes:
    - data:/data
  mem_limit: 512m
  cpus: 1.0
  pids_limit: 256
  depends_on:
    db:
      condition: service_healthy

services:
  db:
    image: postgres:17-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: aihot
      POSTGRES_PASSWORD: \${POSTGRES_PASSWORD}
      POSTGRES_DB: aihot
    volumes:
      - db:/var/lib/postgresql/data
    mem_limit: 384m
    cpus: 0.5
    pids_limit: 128
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U aihot -d aihot"]
      interval: 5s
      timeout: 5s
      retries: 30

  # 迁移 + 种子（industry/sources.json 里尚无的信源；重跑不覆盖已有信源）。跑完退出。
  setup:
    <<: *backend
    restart: "no"
    command: ["sh", "-c", "node scripts/migrate.ts && node scripts/seed.ts"]

  api:
    <<: *backend
    command: ["node", "apps/api/src/main.ts"]
    environment:
      <<: *backend-env
      API_HOST: 0.0.0.0
      API_PORT: "3001"
    depends_on:
      setup:
        condition: service_completed_successfully

  # 默认不采集（COLLECT_ENABLED=false 时 worker 不注册采集任务，排程里采集项也不生效）。
  # 采集一律显式触发：scripts/collect-now.sh 或后台“立即采集”。
  worker:
    <<: *backend
    command: ["node", "apps/worker/src/main.ts"]
    stop_grace_period: 30s
    depends_on:
      setup:
        condition: service_completed_successfully

  web:
    <<: *app
    command: ["node", "apps/web/server.ts"]
    environment:
      NODE_ENV: production
      API_BASE_URL: http://api:3001
      SITE_URL: \${SITE_URL}
      TRUST_PROXY: "false"
      AIHOT_RELEASE: \${AIHOT_RELEASE:-}
      WEB_HOST: 0.0.0.0
      WEB_PORT: "3000"
    ports:
      # web 只绑宿主回环：管理后台(/admin)、写 API 仅本机可达，绝不直通局域网。
      # LAN 只读访问：有 gateway 服务时走它（仅 GET/HEAD、无管理、无写）；否则仅回环。
      - "127.0.0.1:$PORT:3000"
    mem_limit: 512m
    cpus: 1.0
    pids_limit: 256
    depends_on:
      api:
        condition: service_started

volumes:
  db: {}
  data: {}
EOF

# --- LAN 只读网关（可选；--no-lan-gateway 或探测不到 LAN 地址时跳过） --------------
if [ -n "$LAN_ADDR" ]; then
  SITE_TITLE="$(python3 -c "
import json,sys
cfg = json.load(open('$INSTANCE_DIR/site.json', encoding='utf-8'))
print((str(cfg.get('name','')).strip() or 'Domain Hub') + ' · ' + (str(cfg.get('subject','')).strip() or '领域资讯'))" 2>/dev/null || echo 'Domain Hub')"
  GATEWAY_CONF="$INSTANCE_DIR/gateway.conf"
  TEMPLATE="$REPO_ROOT/deploy/core/gateway.conf.template"
  [ -f "$TEMPLATE" ] || { echo "缺少网关模板: $TEMPLATE" >&2; exit 3; }
  python3 - "$TEMPLATE" "$GATEWAY_CONF" "$SITE_TITLE" "$LAN_ADDR" <<'PY'
import sys
tpl, dst, title, addr = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
s = open(tpl, encoding="utf-8").read()
header = ("# LAN 只读网关（实例渲染产物）：站点「%s」，LAN 绑定 %s。\n" % (title, addr))
s = s.replace("# 占位符（渲染时替换）：__SITE_TITLE__ 站点标题（品牌+领域可识别）、__LAN_ADDR__ LAN 绑定地址。\n", header)
s = s.replace("__SITE_TITLE__", title).replace("__LAN_ADDR__", addr)
open(dst, "w", encoding="utf-8").write(s)
PY
  chmod 644 "$GATEWAY_CONF"
  # 网关服务追加进 compose：复用已有 nginx 镜像，仅 LAN 地址绑定，只读挂载配置，
  # 不挂 Docker socket、不特权、不共享旧卷；与 web 同一 compose 网络（web:3000 可达）。
  python3 - "$INSTANCE_DIR/compose.yml" "$LAN_ADDR" "$LAN_PORT" <<'PY'
import sys
p, addr, port = sys.argv[1], sys.argv[2], sys.argv[3]
s = open(p, encoding="utf-8").read()
gateway = f"""
  # LAN 只读网关：仅 {addr}:{port} 绑定到 LAN 地址，仅放行 GET/HEAD 前台；
  # /admin、/api/admin、/api/auth、/api/ingest 等管理与写接口一律 403/405（见 gateway.conf）。
  gateway:
    image: ${{NGINX_IMAGE:-nginx:1.29-alpine}}
    restart: unless-stopped
    command: ["nginx", "-g", "daemon off;"]
    volumes:
      - ./gateway.conf:/etc/nginx/conf.d/default.conf:ro
    ports:
      - "{addr}:{port}:8080"
    mem_limit: 64m
    cpus: 0.25
    pids_limit: 64
    security_opt:
      - no-new-privileges:true
    depends_on:
      web:
        condition: service_started
"""
marker = "\nvolumes:\n"
assert marker in s, "compose 模板变化，volumes 段未找到"
s = s.replace(marker, gateway + marker, 1)
open(p, "w", encoding="utf-8").write(s)
PY
fi

# 信源表放进实例目录，setup 时以只读方式挂给 setup 容器覆盖 industry/sources.json
# （seed.ts 只新增不覆盖；重跑安全）。用 bind mount 只读，不复制进镜像。
# 为保持 compose 简单与可复跑，这里把 sources.json 拷贝为 setup 的只读挂载。
python3 - "$INSTANCE_DIR/compose.yml" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
old = """  setup:
    <<: *backend
    restart: "no"
    command: ["sh", "-c", "node scripts/migrate.ts && node scripts/seed.ts"]
"""
new = """  setup:
    <<: *backend
    restart: "no"
    command: ["sh", "-c", "node scripts/migrate.ts && node scripts/seed.ts"]
    volumes:
      - ./sources.json:/app/industry/sources.json:ro
"""
assert old in s, "compose 模板变化，setup 段未找到"
open(p, "w", encoding="utf-8").write(s.replace(old, new))
PY

# --- 记录实例元信息（不含 secret） --------------------------------------------
LAN_JSON="null"; LAN_PORT_JSON="null"
if [ -n "$LAN_ADDR" ]; then
  LAN_JSON="\"http://$LAN_ADDR:$LAN_PORT\""
  LAN_PORT_JSON="$LAN_PORT"
fi
cat > "$INSTANCE_DIR/instance.json" <<EOF
{
  "name": "$NAME",
  "port": $PORT,
  "siteUrl": "http://localhost:$PORT",
  "lanGateway": $LAN_JSON,
  "lanGatewayPort": $LAN_PORT_JSON,
  "createdAt": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "image": "aihot-app:latest",
  "secretsFile": "env (0600, 本地生成，勿外传)"
}
EOF

echo "实例目录已生成: $INSTANCE_DIR"
echo "下一步: deploy/core/up.sh --name $NAME"
if [ -n "$LAN_ADDR" ]; then
  echo "LAN 只读网关: http://$LAN_ADDR:$LAN_PORT（仅 GET/HEAD 前台；管理后台与写 API 不进 LAN；标题: $SITE_TITLE）"
else
  echo "未生成 LAN 网关（--no-lan-gateway 或未探测到 LAN 地址）：仅本机回环可访问。"
fi
