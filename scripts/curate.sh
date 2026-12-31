#!/usr/bin/env bash
# hub/mvp core A: run the human curation script inside one instance's api container.
# The curation JSON is copied into the container (no host paths mounted), executed, removed.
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
TMP="$(mktemp /tmp/hub-curation-XXXXXX.json)"
trap 'rm -f "$TMP"' EXIT
cp "$CURATION" "$TMP"

docker compose -p "$NAME" --env-file env -f compose.yml cp -a "$TMP" api:/tmp/human-curate-input.json
docker compose -p "$NAME" --env-file env -f compose.yml cp -a "$CURATE_JS" api:/tmp/human-curate.mjs
docker compose -p "$NAME" --env-file env -f compose.yml exec -T api node /tmp/human-curate.mjs /tmp/human-curate-input.json
docker compose -p "$NAME" --env-file env -f compose.yml exec -T api rm -f /tmp/human-curate-input.json /tmp/human-curate.mjs
