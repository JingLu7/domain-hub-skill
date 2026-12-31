#!/usr/bin/env bash
# hub/mvp core A: run the human curation script inside one instance's api container.
# The curation JSON is copied into the container (no host paths mounted), executed, removed.
#
# 模块解析修复（2026-12-31，ERR_MODULE_NOT_FOUND）：
#   human-curate.mjs 用裸说明符 @aihot/* 导入 workspace 模块，Node ESM 解析从
#   「脚本文件自身路径」逐级向上找 node_modules——放 /tmp 下解析不到 /app/node_modules。
#   因此 .mjs 复制进容器内 /app/apps/api/（node 用户可写的镜像工作目录，已实测
#   cp 落盘属主为 node、exec 默认用户可运行可删除），并在该目录内执行；
#   整理 JSON 仍走 /tmp（只被 readFileSync 按路径读取，不参与模块解析）。
#   容器内文件名带 $$ 唯一化，防并发互踩；EXIT trap 无论成败都清理两个临时文件
#   （只删本脚本创建的名字，绝不 glob）；/app 根目录属主是 root，node 用户删不掉
#   那里的文件，所以不往 /app 根放东西。
set -euo pipefail

usage() {
  cat <<'EOF'
用法: scripts/curate.sh --name NAME --curation FILE [--article-id ID ...]
  把人工整理文件送进实例 api 容器执行；整理内容会写库并公开（走官方发布管线）。
  先跑 scripts/list-unread.sh 看有哪些已采集待整理的真实文章。
EOF
}

NAME=""; CURATION=""
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME="${2:?}"; shift 2 ;;
    --curation) CURATION="${2:?}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done
[ -n "$NAME" ] && [ -n "$CURATION" ] || { usage; exit 2; }
[ -f "$CURATION" ] || { echo "找不到整理文件: $CURATION" >&2; exit 2; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTANCE_DIR="$REPO_ROOT/instances/$NAME"
[ -f "$INSTANCE_DIR/compose.yml" ] || { echo "实例不存在: $NAME" >&2; exit 3; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CURATE_JS="$SCRIPT_DIR/human-curate.mjs"
[ -f "$CURATE_JS" ] || { echo "缺少 $CURATE_JS" >&2; exit 3; }

cd "$INSTANCE_DIR"
run_compose() { docker compose -p "$NAME" --env-file env -f compose.yml "$@"; }

# 容器内唯一临时工作文件（$$ = 本脚本 PID；并发调用互不冲突）。
TAG="$$"
IN_JSON="/tmp/hub-curation-${TAG}.json"
IN_MJS="/app/apps/api/human-curate-${TAG}.mjs"

cleanup() {
  run_compose exec -T api rm -f "$IN_JSON" "$IN_MJS" 2>/dev/null || true
}
trap cleanup EXIT

run_compose cp "$CURATION" "api:$IN_JSON"
run_compose cp "$CURATE_JS" "api:$IN_MJS"
run_compose exec -T -w /app/apps/api api node "$IN_MJS" "$IN_JSON"
