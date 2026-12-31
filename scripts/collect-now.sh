#!/usr/bin/env bash
# hub/mvp core A: explicit one-shot collection for one instance (the only way collection runs;
# the worker never schedules it because COLLECT_ENABLED=false).
#
# Runs scripts/collect.ts inside the instance's api image, against the instance database.
# Collection fetches the configured public feeds over the network (public RSS only); it never
# calls a model (MODEL_CALLS_ENABLED=false is enforced by the app) and never pushes anywhere.
set -euo pipefail

usage() {
  cat <<'EOF'
用法: scripts/collect-now.sh --name NAME SOURCE_ID [SOURCE_ID...]
  不给 SOURCE_ID 则采集 instances/<name>/sources.json 里的全部信源。
EOF
}

NAME=""; shift $(( $# ? 1 : 0 )) 2>/dev/null || true
NAME="${1:-}"; [ -n "$NAME" ] || { usage; exit 2; }
shift
SOURCE_IDS=("$@")

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTANCE_DIR="$REPO_ROOT/instances/$NAME"
[ -f "$INSTANCE_DIR/compose.yml" ] || { echo "实例不存在: $NAME" >&2; exit 3; }

if [ ${#SOURCE_IDS[@]} -eq 0 ]; then
  mapfile -t SOURCE_IDS < <(python3 -c "
import json
d = json.load(open('$INSTANCE_DIR/sources.json', encoding='utf-8'))
print('\n'.join(s['id'] for s in d['sources']))")
fi
[ ${#SOURCE_IDS[@]} -gt 0 ] || { echo "没有信源可采集" >&2; exit 0; }

cd "$INSTANCE_DIR"
# collect.ts 走 QUEUES.fetchSource 需要 worker 在跑；这里直接用 collectSource(force) 同步执行，
# 与上游 scripts/collect.ts 相同入口。采集入队处理任务，但 MODEL_CALLS_ENABLED=false 时
# 分析步骤会以 "off" 失败而等待（不消耗、不外呼），文章保持待处理状态，等人工整理。
docker compose -p "$NAME" --env-file env -f compose.yml exec -T api node scripts/collect.ts "${SOURCE_IDS[@]}"
