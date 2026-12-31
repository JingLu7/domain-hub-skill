#!/usr/bin/env bash
# hub/mvp core A: bring one AIHOT domain-site instance up (or re-run safely).
# Re-running never wipes the database: volumes persist; setup re-applies migrations
# (idempotent) and re-seeds only sources that are not there yet.
set -euo pipefail

usage() {
  cat <<'EOF'
用法: deploy/core/up.sh --name NAME [--build] [--down] [--logs] [--ps]

  --name   实例名（new-instance.sh 创建的那个）
  --build  从干净 git archive 重新构建 aihot-app 镜像（默认用本机已缓存镜像）
  --down   停止并移除本实例容器（保留卷，数据不丢）
  --logs   显示日志后退出
  --ps     显示状态后退出
EOF
}

NAME="" DO_BUILD=0 DO_DOWN=0 DO_LOGS=0 DO_PS=0
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME="${2:?}"; shift 2 ;;
    --build) DO_BUILD=1; shift ;;
    --down) DO_DOWN=1; shift ;;
    --logs) DO_LOGS=1; shift ;;
    --ps) DO_PS=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done
[ -n "$NAME" ] || { usage; exit 2; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
INSTANCE_DIR="$REPO_ROOT/instances/$NAME"
COMPOSE="$INSTANCE_DIR/compose.yml"
[ -f "$COMPOSE" ] || { echo "实例不存在: $INSTANCE_DIR（先跑 new-instance.sh）" >&2; exit 3; }

cd "$INSTANCE_DIR"
run_compose() { docker compose -p "$NAME" --env-file env -f compose.yml "$@"; }

if [ "$DO_DOWN" = "1" ]; then
  run_compose down --remove-orphans
  echo "已停止实例 $NAME（卷保留：${NAME}_db / ${NAME}_data）"
  exit 0
fi

# 运行前核查
echo "== 运行前核查 =="
# 1. 镜像存在
if [ "$DO_BUILD" != "1" ]; then
  if ! docker image inspect aihot-app:latest >/dev/null 2>&1; then
    echo "本机没有 aihot-app:latest 镜像。先跑 deploy/core/build-image.sh，或加 --build。" >&2
    exit 4
  fi
  echo "镜像: $(docker image inspect aihot-app:latest --format '{{.Id}} {{.Created}}')"
fi
# 2. env 权限
PERM=$(stat -c '%a' "$INSTANCE_DIR/env" 2>/dev/null || echo "?")
if [ "$PERM" != "600" ]; then
  echo "警告: env 权限是 $PERM，应为 600" >&2
  chmod 600 "$INSTANCE_DIR/env"
fi
# 3. 端口空闲（若容器已在跑则跳过）
if ! run_compose ps --status running 2>/dev/null | grep -q web; then
  PORT=$(python3 -c "import json;print(json.load(open('$INSTANCE_DIR/instance.json'))['port'])")
  LAN_PORT=$(python3 -c "import json;print(json.load(open('$INSTANCE_DIR/instance.json')).get('lanGatewayPort') or '')")
  for p in $PORT $LAN_PORT; do
    [ -n "$p" ] || continue
    if ss -tln 2>/dev/null | grep -Eq "[:.]$p([[:space:]]|$)"; then
      echo "端口 $p 被占用且本实例 web 未运行" >&2; exit 5
    fi
  done
fi
# 4. compose 配置离线校验
run_compose config --quiet

if [ "$DO_BUILD" = "1" ]; then
  "$REPO_ROOT/deploy/core/build-image.sh" --tag aihot-app:latest
fi

echo "== 启动实例 $NAME =="
run_compose up -d
run_compose ps

if [ "$DO_LOGS" = "1" ]; then
  run_compose logs --tail 50
  exit 0
fi
if [ "$DO_PS" = "1" ]; then
  exit 0
fi

PORT=$(python3 -c "import json;print(json.load(open('$INSTANCE_DIR/instance.json'))['port'])")
LAN_URL=$(python3 -c "import json;print(json.load(open('$INSTANCE_DIR/instance.json')).get('lanGateway') or '')")
echo
echo "实例 $NAME 已启动: http://localhost:$PORT （后台 /admin，仅本机回环）"
[ -n "$LAN_URL" ] && echo "LAN 只读网关: $LAN_URL （仅 GET/HEAD 前台；管理后台与写 API 不进 LAN）"
echo "管理员密码在 $INSTANCE_DIR/env 的 ADMIN_PASSWORD（0600，自行查看，勿外传）"
